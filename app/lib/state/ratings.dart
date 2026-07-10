import 'package:openapi/api.dart';
import '../app_config.dart';

Future<void> submitUserRating({
  required int requestId,
  required SubmitUserRatingRequest userRating,
}) async {
  await AppConfig.wsApi!.submitUserRating(requestId, userRating);
}

Future<void> submitItemRating({
  required int requestId,
  required SubmitItemRatingRequest itemRating,
}) async {
  await AppConfig.wsApi!.submitItemRating(requestId, itemRating);
}
