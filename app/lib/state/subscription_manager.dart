import 'dart:async';
import 'dart:collection';
import 'package:flutter/foundation.dart';
import 'websocket.dart';

class _Subscription {
  final StreamController<dynamic> controller;
  final String topic;
  final int? topicId;

  _Subscription(this.controller, this.topic, this.topicId);
}

class SubscriptionManager {
  final WebSocketService _ws;
  final _subs = HashMap<String, _Subscription>();

  SubscriptionManager(this._ws);

  Stream<T?> subscribe<T>(
    String topic,
    int? topicId,
    T? Function(Map<String, dynamic>) fromJson,
  ) {
    final key = _makeKey(topic, topicId);

    final existing = _subs[key];
    if (existing != null) {
      return existing.controller.stream.map((d) {
        if (d == null) return null;
        return fromJson(d as Map<String, dynamic>);
      });
    }

    final controller = StreamController<dynamic>();
    _subs[key] = _Subscription(controller, topic, topicId);

    _doSubscribe(controller, key, topic, topicId);

    return controller.stream.map((d) {
      if (d == null) return null;
      return fromJson(d as Map<String, dynamic>);
    });
  }

  Future<void> _doSubscribe(
    StreamController<dynamic> controller,
    String key,
    String topic,
    int? topicId,
  ) async {
    try {
      final result = await _ws.request('sub', {
        'topic': topic,
        if (topicId != null) 'topic_id': topicId,
      });
      if (!controller.isClosed) {
        controller.add(result);
      }
    } catch (e) {
      debugPrint('[sub] subscribe error topic=$topic topic_id=$topicId: $e');
      if (!controller.isClosed) {
        controller.addError(e);
      }
    }
  }

  void handleUpdate(String topic, int? topicId, dynamic data) {
    final key = _makeKey(topic, topicId);
    final sub = _subs[key];
    if (sub != null && !sub.controller.isClosed) {
      sub.controller.add(data);
    }
  }

  Future<void> unsubscribe(String topic, int? topicId) async {
    final key = _makeKey(topic, topicId);
    final sub = _subs.remove(key);
    if (sub != null && !sub.controller.isClosed) {
      await sub.controller.close();
    }
    try {
      await _ws.request('unsub', {
        'topic': topic,
        if (topicId != null) 'topic_id': topicId,
      });
    } catch (_) {}
  }

  Future<void> resubscribeAll() async {
    final entries = _subs.entries.toList();
    for (final entry in entries) {
      final sub = entry.value;
      if (sub.controller.isClosed) continue;
      try {
        final result = await _ws.request('sub', {
          'topic': sub.topic,
          if (sub.topicId != null) 'topic_id': sub.topicId,
        });
        if (!sub.controller.isClosed) {
          sub.controller.add(result);
        }
      } catch (e) {
        debugPrint('[sub] resubscribe error topic=${sub.topic}: $e');
        if (!sub.controller.isClosed) {
          sub.controller.addError(e);
        }
      }
    }
  }

  void rejectAll(Object error) {
    for (final entry in _subs.entries) {
      final sub = entry.value;
      if (!sub.controller.isClosed) {
        sub.controller.addError(error);
      }
    }
  }

  String _makeKey(String topic, int? topicId) =>
      topicId != null ? '$topic:$topicId' : topic;
}
