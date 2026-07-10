import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:openapi/api.dart' show ApiException;
import 'package:web_socket_channel/web_socket_channel.dart';
import '../app_config.dart';
import '../services/notification_service.dart';
import 'auth.dart';
import 'renting.dart';
import 'ws_api_client.dart';

final webSocketProvider = Provider<WebSocketService>((ref) {
  final service = WebSocketService(ref);
  ref.onDispose(() => service.dispose());
  return service;
});

class WebSocketService {
  final Ref _ref;
  WebSocketChannel? _channel;
  StreamSubscription? _subscription;
  Timer? _reconnectTimer;
  bool _disposed = false;
  int _reconnectAttempts = 0;
  final Map<String, Completer<Object?>> _pending = {};
  final Set<String> _pendingKeys = {};
  int _reqCounter = 0;
  // ignore: unused_field
  bool _authenticated = false;
  late final WsApiClient api;

  int? currentChatRequestId;

  WebSocketService(this._ref) {
    api = WsApiClient((action, data) => request(action, data));
    AppConfig.wsApi = api;
    _setupAuthListener();
    _connect();
  }

  void _setupAuthListener() {
    _ref.listen(authProvider, (previous, next) {
      final user = next.value;
      if (user != null) {
        _sendAuth();
      }
    });
  }

  String get _wsBaseUrl {
    const restBase = AppConfig.apiBaseUrl;
    if (restBase.startsWith('http://') || restBase.startsWith('https://')) {
      final uri = Uri.parse(restBase);
      return Uri(
        scheme: uri.scheme == 'https' ? 'wss' : 'ws',
        host: uri.host,
        port: uri.port,
        path: '/ws',
      ).toString();
    }
    final page = Uri.base;
    return Uri(
      scheme: page.scheme == 'https' ? 'wss' : 'ws',
      host: page.host,
      port: page.port,
      path: '/ws',
    ).toString();
  }

  void _connect() {
    if (_disposed) return;
    _disconnect();

    try {
      _channel = WebSocketChannel.connect(Uri.parse(_wsBaseUrl));
      _subscription = _channel!.stream.listen(
        _onMessage,
        onError: (e) {
          debugPrint('[ws] stream error: $e');
          _rejectAllPending();
          _scheduleReconnect();
        },
        onDone: () {
          debugPrint('[ws] stream closed');
          _rejectAllPending();
          _scheduleReconnect();
        },
      );
      Future.delayed(const Duration(milliseconds: 100), _sendAuthIfToken);
    } catch (e) {
      debugPrint('[ws] connect error: $e');
      _scheduleReconnect();
    }
  }

  void _sendAuthIfToken() {
    final token = AppConfig.accessToken as String?;
    if (token != null && token.isNotEmpty) {
      _sendAuth();
    }
  }

  void _sendAuth() {
    if (_channel == null) return;
    final token = AppConfig.accessToken as String?;
    if (token == null || token.isEmpty) return;
    debugPrint('[ws] Sending auth');
    _channel?.sink.add(jsonEncode({'type': 'auth', 'token': token}));
  }

  Future<dynamic> request(
    String action,
    Map<String, dynamic> data,
  ) async {
    final id = 'r${++_reqCounter}';
    final completer = Completer<dynamic>();
    _pending[id] = completer;
    _pendingKeys.add(id);

    final msg = jsonEncode({
      'id': id,
      'type': action,
      'data': data,
    });

    if (_channel == null) {
      _pending.remove(id);
      _pendingKeys.remove(id);
      throw WsConnectionException('WebSocket not connected');
    }

    _channel!.sink.add(msg);

    try {
      return await completer.future.timeout(const Duration(seconds: 15));
    } on TimeoutException {
      _pending.remove(id);
      _pendingKeys.remove(id);
      throw WsTimeoutException('Request $action timed out');
    }
  }

  void _onMessage(dynamic raw) {
    _reconnectAttempts = 0;
    try {
      final msg = jsonDecode(raw as String) as Map<String, dynamic>;

      // Auth response
      if (msg['type'] == 'auth') {
        debugPrint('[ws] Auth response: ${msg['status']}');
        _authenticated = msg['status'] == 'ok';
        return;
      }

      // Push event (no id) — invalidate providers
      if (!msg.containsKey('id') || msg['id'] == null) {
        final type = msg['type'] as String?;
        final requestId = msg['rent_request_id'] as int?;
        if (type == null || requestId == null) return;

        debugPrint('[ws] Push event: $type for request $requestId');
        _ref.invalidate(rentRequestProvider(requestId));
        _ref.invalidate(myRentRequestsProvider);

        final currentChatId = currentChatRequestId;
        if (requestId != currentChatId) {
          _showNotification(type);
        }
        return;
      }

      // Response to a pending request
      final id = msg['id'] as String?;
      if (id != null && _pendingKeys.contains(id)) {
        final completer = _pending.remove(id);
        _pendingKeys.remove(id);
        if (completer != null) {
          if (msg['status'] == 'ok') {
            completer.complete(msg['data']);
          } else {
            final err = msg['error'] as Map<String, dynamic>?;
            final code = err?['code'] ?? 500;
            final message = err?['message'] ?? 'Unknown error';
            completer.completeError(
              WsResponseException(code as int, message as String),
            );
          }
        }
      }
    } catch (e) {
      debugPrint('[ws] malformed message: $e');
    }
  }

  void _rejectAllPending() {
    for (final entry in _pending.entries) {
      if (!entry.value.isCompleted) {
        entry.value.completeError(WsConnectionException('WebSocket disconnected'));
      }
    }
    _pending.clear();
    _pendingKeys.clear();
  }

  void _scheduleReconnect() {
    if (_disposed) return;
    _reconnectAttempts++;
    const maxAttempts = 10;
    if (_reconnectAttempts > maxAttempts) {
      debugPrint('[ws] max reconnect attempts ($maxAttempts) reached, giving up');
      return;
    }
    _reconnectTimer?.cancel();
    final raw = 1000 * (1 << (_reconnectAttempts - 1));
    final ms = raw < 30000 ? raw : 30000;
    debugPrint('[ws] reconnect $_reconnectAttempts/$maxAttempts in ${ms}ms');
    _reconnectTimer = Timer(Duration(milliseconds: ms), _connect);
  }

  void _disconnect() {
    _reconnectTimer?.cancel();
    _subscription?.cancel();
    _subscription = null;
    _channel?.sink.close();
    _channel = null;
  }

  void dispose() {
    _disposed = true;
    _rejectAllPending();
    _disconnect();
  }

  String _notificationBody(String type) {
    if (type.startsWith('message')) return 'Neue Nachricht';
    if (type.startsWith('offer.created')) return 'Neues Angebot';
    if (type.startsWith('offer.accepted')) return 'Angebot akzeptiert';
    if (type.startsWith('borrow')) return 'Ausleihe bestätigt';
    if (type.startsWith('return')) return 'Rückgabe bestätigt';
    return 'Neues Ereignis in einer Anfrage';
  }

  void _showNotification(String type) {
    NotificationService().showMessageNotification(
      title: 'Neue Aktivität',
      body: _notificationBody(type),
    );
  }
}

class WsConnectionException implements Exception {
  final String message;
  WsConnectionException(this.message);

  @override
  String toString() => 'WsConnectionException: $message';
}

class WsTimeoutException implements Exception {
  final String message;
  WsTimeoutException(this.message);

  @override
  String toString() => 'WsTimeoutException: $message';
}

class WsResponseException extends ApiException {
  WsResponseException(super.code, super.message);
}
