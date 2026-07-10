// See docs/rent-request-chat-flow.md — state machine, providers, and subscriptions.
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:openapi/api.dart';
import '../app_config.dart';
import 'auth.dart';
import 'websocket.dart';

final myRentRequestsProvider =
    FutureProvider<List<RentRequestOverview>>((ref) async {
  final user = ref.watch(authProvider).value;
  if (user == null) return [];
  return await AppConfig.wsApi!.getRentRequests();
});

final rentRequestProvider =
    StreamProvider.autoDispose.family<RentRequestDetail?, int>(
  (ref, requestId) {
    final sub = ref.watch(subscriptionManagerProvider);
    ref.onDispose(() => sub.unsubscribe('rent-requests', requestId));
    return sub.subscribe('rent-requests', requestId, RentRequestDetail.fromJson);
  },
);

Future<int?> createRentRequest(int itemId) async {
  try {
    return await AppConfig.wsApi!.createRentRequest(itemId);
  } catch (_) {
    return null;
  }
}

Future<void> sendMessage(int requestId, String content) async {
  await AppConfig.wsApi!.sendMessage(
    requestId,
    SendMessageRequest(content: content),
  );
}

Future<void> createOffer(
    int requestId, DateTime startDate, DateTime endDate) async {
  await AppConfig.wsApi!.createOffer(
    requestId,
    CreateOfferRequest(startDate: startDate, endDate: endDate),
  );
}

Future<void> acceptOffer(int offerId) async {
  await AppConfig.wsApi!.acceptOffer(offerId);
}

Future<void> confirmBorrow(int requestId) async {
  await AppConfig.wsApi!.confirmBorrow(requestId);
}

Future<void> confirmReturn(int requestId) async {
  await AppConfig.wsApi!.confirmReturn(requestId);
}

Future<void> markRentRequestRead(int requestId) async {
  await AppConfig.wsApi!.markRentRequestRead(requestId);
}
