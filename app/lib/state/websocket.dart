import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:openapi/api.dart' show ApiException;
import 'package:web_socket_channel/web_socket_channel.dart';
import '../app_config.dart';
import '../services/notification_service.dart';
import 'subscription_manager.dart';
import 'ws_api_client.dart';

final webSocketProvider = Provider<WebSocketService>((ref) {
  final service = WebSocketService();
  ref.onDispose(() => service.dispose());
  return service;
});

final subscriptionManagerProvider = Provider<SubscriptionManager>((ref) {
  return ref.watch(webSocketProvider).subManager;
});

class WebSocketService {
  WebSocketChannel? _channel;
  StreamSubscription? _subscription;
  Timer? _reconnectTimer;
  bool _disposed = false;
  int _reconnectAttempts = 0;
  final Map<String, Completer<Object?>> _pending = {};
  final Set<String> _pendingKeys = {};
  int _reqCounter = 0;
  bool _authenticated = false;
  late final WsApiClient api;
  late final SubscriptionManager subManager;

  int? currentChatRequestId;

  WebSocketService() {
    subManager = SubscriptionManager(this);
    api = WsApiClient((action, data) => request(action, data));
    AppConfig.wsApi = api;
    _connect();
  }

  void sendAuth() {
    if (_channel == null) return;
    final token = AppConfig.accessToken;
    if (token.isEmpty) return;
    debugPrint('[ws] Sending auth');
    _channel?.sink.add(jsonEncode({'type': 'auth', 'token': token}));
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
          subManager.rejectAll(WsConnectionException('WebSocket disconnected'));
          _scheduleReconnect();
        },
        onDone: () {
          debugPrint('[ws] stream closed');
          _rejectAllPending();
          subManager.rejectAll(WsConnectionException('WebSocket disconnected'));
          _scheduleReconnect();
        },
      );
      _sendAuthIfToken();
    } catch (e) {
      debugPrint('[ws] connect error: $e');
      _scheduleReconnect();
    }
  }

  void _sendAuthIfToken() {
    final token = AppConfig.accessToken;
    if (token.isNotEmpty) {
      sendAuth();
    }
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
        if (_authenticated) {
          debugPrint('[ws] Authenticated, resubscribing topics');
          subManager.resubscribeAll();
        }
        return;
      }

      // Update push (no id) — route to subscription manager
      final hasId = msg.containsKey('id') && msg['id'] != null;
      if (!hasId && msg['type'] == 'update') {
        final topic = msg['topic'] as String?;
        final topicId = msg['topic_id'] as int?;
        if (topic == null) return;

        debugPrint('[ws] Update: $topic topic_id=$topicId');

        // Show notification for rent-request updates on unwatched chat
        if (topic == 'rent-requests' && topicId != null) {
          final currentChatId = currentChatRequestId;
          if (topicId != currentChatId) {
            _showNotification();
          }
        }

        subManager.handleUpdate(topic, topicId, msg['data']);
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

  void _showNotification() {
    NotificationService().showMessageNotification(
      title: 'Neue Aktivität',
      body: 'Neues Ereignis in einer Anfrage',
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
