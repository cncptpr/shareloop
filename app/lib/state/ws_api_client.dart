import 'package:openapi/api.dart';

class WsApiClient {
  final Future<dynamic> Function(String action, Map<String, dynamic> data) _send;

  WsApiClient(this._send);

  Future<List<ItemOverview>> getFeaturedItems({LatLng? latLng}) async {
    final data = <String, dynamic>{};
    if (latLng != null) {
      data['lat'] = latLng.lat;
      data['lng'] = latLng.lng;
    }
    final result = await _send('items:featured', data);
    return _parseList(result, ItemOverview.fromJson);
  }

  Future<List<ItemOverview>> searchItems({ItemSearchRequest? itemSearchRequest}) async {
    final result = await _send('items:search', itemSearchRequest?.toJson() ?? {});
    return _parseList(result, ItemOverview.fromJson);
  }

  Future<CreateItemResponse?> createItem(CreateItemRequest request) async {
    final result = await _send('items:create', request.toJson());
    if (result == null) return null;
    return CreateItemResponse.fromJson(result as Map<String, dynamic>);
  }

  Future<ItemDetail?> getItem(int itemId) async {
    final result = await _send('items:get', {'item_id': itemId});
    if (result == null) return null;
    return ItemDetail.fromJson(result as Map<String, dynamic>);
  }

  Future<CreateItemResponse?> updateItem(int itemId, UpdateItemRequest request) async {
    final result = await _send('items:update', {
      'item_id': itemId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return CreateItemResponse.fromJson(result as Map<String, dynamic>);
  }

  Future<void> deleteItem(int itemId) async {
    await _send('items:delete', {'item_id': itemId});
  }

  Future<List<DateRange>> getBookedDates(int itemId) async {
    final result = await _send('items:booked-dates', {'item_id': itemId});
    return _parseList(result, DateRange.fromJson);
  }

  Future<ItemEditDetail?> getItemEdit(int itemId) async {
    final result = await _send('items:get-edit', {'item_id': itemId});
    if (result == null) return null;
    return ItemEditDetail.fromJson(result as Map<String, dynamic>);
  }

  Future<UploadItemImageResponse?> uploadItemImage(int itemId, UploadItemImageRequest request) async {
    final result = await _send('items:images:upload', {
      'item_id': itemId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return UploadItemImageResponse.fromJson(result as Map<String, dynamic>);
  }

  Future<void> editItemImages(int itemId, EditItemImagesRequest request) async {
    await _send('items:images:edit', {
      'item_id': itemId,
      ...request.toJson(),
    });
  }

  Future<RentRequestDetail?> createRentRequest(int itemId) async {
    final result = await _send('rent-requests:create', {'item_id': itemId});
    if (result == null) return null;
    return RentRequestDetail.fromJson(result as Map<String, dynamic>);
  }

  Future<List<RentRequestOverview>> getRentRequests() async {
    final result = await _send('rent-requests:list', {});
    return _parseList(result, RentRequestOverview.fromJson);
  }

  Future<RentRequestDetail?> getRentRequest(int requestId) async {
    final result = await _send('rent-requests:get', {'request_id': requestId});
    if (result == null) return null;
    return RentRequestDetail.fromJson(result as Map<String, dynamic>);
  }

  Future<void> markRentRequestRead(int requestId) async {
    await _send('rent-requests:mark-read', {'request_id': requestId});
  }

  Future<Message?> sendMessage(int requestId, SendMessageRequest request) async {
    final result = await _send('rent-requests:messages:send', {
      'request_id': requestId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return Message.fromJson(result as Map<String, dynamic>);
  }

  Future<RentOffer?> createOffer(int requestId, CreateOfferRequest request) async {
    final result = await _send('rent-requests:offers:create', {
      'request_id': requestId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return RentOffer.fromJson(result as Map<String, dynamic>);
  }

  Future<RentOffer?> acceptOffer(int offerId) async {
    final result = await _send('offers:accept', {'offer_id': offerId});
    if (result == null) return null;
    return RentOffer.fromJson(result as Map<String, dynamic>);
  }

  Future<RentRequestDetail?> confirmBorrow(int requestId) async {
    final result = await _send('rent-requests:confirm-borrow', {'request_id': requestId});
    if (result == null) return null;
    return RentRequestDetail.fromJson(result as Map<String, dynamic>);
  }

  Future<RentRequestDetail?> confirmReturn(int requestId) async {
    final result = await _send('rent-requests:confirm-return', {'request_id': requestId});
    if (result == null) return null;
    return RentRequestDetail.fromJson(result as Map<String, dynamic>);
  }

  Future<UserRating?> submitUserRating(int requestId, SubmitUserRatingRequest request) async {
    final result = await _send('ratings:user:submit', {
      'request_id': requestId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return UserRating.fromJson(result as Map<String, dynamic>);
  }

  Future<ItemRating?> submitItemRating(int requestId, SubmitItemRatingRequest request) async {
    final result = await _send('ratings:item:submit', {
      'request_id': requestId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return ItemRating.fromJson(result as Map<String, dynamic>);
  }

  Future<UserProfile?> getUserProfile(int userId) async {
    final result = await _send('users:profile:get', {'user_id': userId});
    if (result == null) return null;
    return UserProfile.fromJson(result as Map<String, dynamic>);
  }

  Future<UserProfile?> updateUserProfile(int userId, UpdateUserProfileRequest request) async {
    final result = await _send('users:profile:update', {
      'user_id': userId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return UserProfile.fromJson(result as Map<String, dynamic>);
  }

  Future<List<ItemOverview>> getUserItems(int userId) async {
    final result = await _send('users:items', {'user_id': userId});
    return _parseList(result, ItemOverview.fromJson);
  }

  Future<List<UserRatingDetail>> getUserRatings(int userId) async {
    final result = await _send('users:ratings', {'user_id': userId});
    return _parseList(result, UserRatingDetail.fromJson);
  }

  Future<void> followUser(int userId) async {
    await _send('users:follow', {'user_id': userId});
  }

  Future<void> unfollowUser(int userId) async {
    await _send('users:unfollow', {'user_id': userId});
  }

  Future<UploadItemImageResponse?> uploadUserAvatar(int userId, UploadItemImageRequest request) async {
    final result = await _send('users:avatar:upload', {
      'user_id': userId,
      ...request.toJson(),
    });
    if (result == null) return null;
    return UploadItemImageResponse.fromJson(result as Map<String, dynamic>);
  }

  Future<void> deleteUserAvatar(int userId) async {
    await _send('users:avatar:delete', {'user_id': userId});
  }

  Future<LoginResult?> register(String email, String password, String name) async {
    final result = await _send('auth:register', {
      'email': email,
      'password': password,
      'name': name,
    });
    if (result == null) return null;
    return LoginResult.fromJson(result as Map<String, dynamic>);
  }

  Future<LoginResult?> login(String email, String password) async {
    final result = await _send('auth:login', {
      'email': email,
      'password': password,
    });
    if (result == null) return null;
    return LoginResult.fromJson(result as Map<String, dynamic>);
  }

  Future<LoginResult?> refresh(String refreshToken) async {
    final result = await _send('auth:refresh', {
      'refresh_token': refreshToken,
    });
    if (result == null) return null;
    return LoginResult.fromJson(result as Map<String, dynamic>);
  }

  Future<User?> verify() async {
    final result = await _send('auth:verify', {});
    if (result == null) return null;
    return User.fromJson(result as Map<String, dynamic>);
  }

  Future<void> logout() async {
    await _send('auth:logout', {});
  }

  Future<ServerInfo?> getInfo() async {
    final result = await _send('seeding:info', {});
    if (result == null) return null;
    return ServerInfo.fromJson(result as Map<String, dynamic>);
  }

  Future<void> seedDatabase() async {
    await _send('seeding:seed', {});
  }

  Future<void> declineSeed() async {
    await _send('seeding:decline', {});
  }

  List<T> _parseList<T>(
    dynamic result,
    T? Function(dynamic) fromJson,
  ) {
    if (result == null) return [];
    if (result is List) {
      return result.map((e) => fromJson(e)).whereType<T>().toList();
    }
    return [];
  }
}
