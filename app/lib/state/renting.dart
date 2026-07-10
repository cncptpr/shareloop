// See docs/rent-request-chat-flow.md — state machine, providers, and invalidation rules.
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:openapi/api.dart';
import '../app_config.dart';
import 'auth.dart';

final myRentRequestsProvider =
    FutureProvider<List<RentRequestOverview>>((ref) async {
  final user = ref.watch(authProvider).value;
  if (user == null) return [];
  return await AppConfig.wsApi!.getRentRequests();
});

final rentRequestProvider =
    FutureProvider.autoDispose.family<RentRequestDetail?, int>(
  (ref, requestId) async {
    try {
      return await AppConfig.wsApi!.getRentRequest(requestId);
    } catch (_) {
      return null;
    }
  },
);

Future<RentRequestDetail?> createRentRequest(int itemId) async {
  try {
    return await AppConfig.wsApi!.createRentRequest(itemId);
  } catch (_) {
    return null;
  }
}

Future<Message?> sendMessage(int requestId, String content) async {
  try {
    return await AppConfig.wsApi!.sendMessage(
      requestId,
      SendMessageRequest(content: content),
    );
  } catch (_) {
    return null;
  }
}

Future<RentOffer?> createOffer(
    int requestId, DateTime startDate, DateTime endDate) async {
  try {
    return await AppConfig.wsApi!.createOffer(
      requestId,
      CreateOfferRequest(startDate: startDate, endDate: endDate),
    );
  } catch (_) {
    return null;
  }
}

Future<RentOffer?> acceptOffer(int offerId) async {
  try {
    return await AppConfig.wsApi!.acceptOffer(offerId);
  } catch (_) {
    return null;
  }
}

Future<RentRequestDetail?> confirmBorrow(int requestId) async {
  try {
    return await AppConfig.wsApi!.confirmBorrow(requestId);
  } catch (_) {
    return null;
  }
}

Future<RentRequestDetail?> confirmReturn(int requestId) async {
  try {
    return await AppConfig.wsApi!.confirmReturn(requestId);
  } catch (_) {
    return null;
  }
}

Future<void> markRentRequestRead(int requestId) async {
  try {
    await AppConfig.wsApi!.markRentRequestRead(requestId);
  } catch (_) {}
}
