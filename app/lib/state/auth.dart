import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:openapi/api.dart';
import 'package:shareloop/app_config.dart';
import 'package:shareloop/state/token_storage.dart';

enum AuthStatus { initial, authenticated, unauthenticated }

final authStatusNotifier = ValueNotifier(AuthStatus.initial);

final authProvider = FutureProvider<User?>((ref) async {
  final user = await _fetchUser();
  authStatusNotifier.value =
      user != null ? AuthStatus.authenticated : AuthStatus.unauthenticated;
  return user;
});

Future<User?> _fetchUser() async {
  debugPrint('[auth] _fetchUser start');
  final has = await hasTokens();
  debugPrint('[auth] hasTokens=$has');
  if (!has) {
    debugPrint('[auth] no tokens, returning null');
    return null;
  }

  final token = await getAccessToken();
  if (token == null) {
    debugPrint('[auth] null token, returning null');
    await deleteTokens();
    authStatusNotifier.value = AuthStatus.unauthenticated;
    return null;
  }
  debugPrint('[auth] accessToken=${token.substring(0, token.length > 20 ? 20 : token.length)}...');
  AppConfig.accessToken = token;

  final userIdStr = await getUserId();
  if (userIdStr == null) {
    debugPrint('[auth] no userId stored, returning null');
    await deleteTokens();
    authStatusNotifier.value = AuthStatus.unauthenticated;
    return null;
  }
  final userId = int.tryParse(userIdStr);
  if (userId == null) {
    debugPrint('[auth] invalid userId, returning null');
    await deleteTokens();
    authStatusNotifier.value = AuthStatus.unauthenticated;
    return null;
  }

  debugPrint('[auth] user id=$userId from storage');
  return User(
    id: userId,
    email: '',
    lastOnlineAt: DateTime.now(),
    createdAt: DateTime.now(),
  );
}

Future<User> register(String email, String password, String name) async {
  final result = await AppConfig.wsApi!.register(email, password, name);
  if (result == null) throw UnauthorizedException.loginFailed;

  await saveTokens(access: result.accessToken, refresh: result.refreshToken);
  await saveUserId(result.user.id);
  AppConfig.accessToken = result.accessToken;
  authStatusNotifier.value = AuthStatus.authenticated;

  return result.user;
}

Future<User> login(String email, String password) async {
  debugPrint('[auth] login start email=$email');
  try {
    final result = await AppConfig.wsApi!.login(email, password);
    if (result == null) throw UnauthorizedException.loginFailed;

    debugPrint('[auth] login succeeded, saving tokens');
    await saveTokens(access: result.accessToken, refresh: result.refreshToken);
    await saveUserId(result.user.id);
    AppConfig.accessToken = result.accessToken;
    debugPrint('[auth] tokens saved, setting authenticated');
    authStatusNotifier.value = AuthStatus.authenticated;

    return result.user;
  } on ApiException {
    throw UnauthorizedException.loginFailed;
  }
}

Future<void> logout() async {
  try {
    await AppConfig.wsApi!.logout();
  } on ApiException {
    // ignore server errors — still clear local state
  }
  await deleteTokens();
  await deleteUserId();
  AppConfig.accessToken = '';
  authStatusNotifier.value = AuthStatus.unauthenticated;
}
