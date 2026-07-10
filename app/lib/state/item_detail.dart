import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:openapi/api.dart';
import 'websocket.dart';

final itemDetailProvider = StreamProvider.autoDispose.family<ItemDetail, int>((ref, itemId) {
  final sub = ref.watch(subscriptionManagerProvider);
  ref.onDispose(() => sub.unsubscribe('items', itemId));
  return sub.subscribe('items', itemId, ItemDetail.fromJson).map((x) => x!);
});
