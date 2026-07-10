// See docs/item-edit-create-flow.md — Riverpod provider is the single source of truth.
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import 'package:openapi/api.dart';
import 'package:shareloop/app_config.dart';
import 'package:shareloop/state/location_search.dart';
import 'package:uuid/uuid.dart';

const dummyCategories = [
  'Elektronik',
  'Werkzeug',
  'Sport',
  'Bücher',
  'Outdoor',
  'Sonstiges',
];

sealed class ItemImage {}

class LocalItemImage implements ItemImage {
  final XFile file;
  LocalItemImage({required this.file});
}

class ServerItemImage implements ItemImage {
  final UuidValue uuid;

  ServerItemImage({required this.uuid});

  ServerItemImage markDeleted() => ServerItemImage(uuid: uuid);
}

class ItemFormState {
  final String title;
  final String description;
  final String category;
  final double? pricePerDay;
  final List<ItemImage> images;
  final List<UuidValue> deletedServerImages;
  final SelectedLocation? selectedLocation;
  final bool isLoading;
  final String? loadError;

  const ItemFormState({
    this.title = '',
    this.description = '',
    this.category = '',
    this.pricePerDay,
    this.images = const [],
    this.deletedServerImages = const [],
    this.selectedLocation,
    this.isLoading = false,
    this.loadError,
  });

  ItemFormState copyWith({
    String? title,
    String? description,
    String? category,
    double? pricePerDay,
    List<ItemImage>? images,
    List<UuidValue>? deletedServerImages,
    SelectedLocation? selectedLocation,
    bool? isLoading,
    String? loadError,
  }) {
    return ItemFormState(
      title: title ?? this.title,
      description: description ?? this.description,
      category: category ?? this.category,
      pricePerDay: pricePerDay ?? this.pricePerDay,
      images: images ?? this.images,
      deletedServerImages: deletedServerImages ?? this.deletedServerImages,
      selectedLocation: selectedLocation ?? this.selectedLocation,
      isLoading: isLoading ?? this.isLoading,
      loadError: loadError,
    );
  }
}

class ItemFormNotifier extends Notifier<ItemFormState> {
  @override
  ItemFormState build() => const ItemFormState();

  void setTitle(String v) => state = state.copyWith(title: v);
  void setDescription(String v) => state = state.copyWith(description: v);
  void setCategory(String? v) => state = state.copyWith(category: v);
  void setPricePerDay(double? v) => state = state.copyWith(pricePerDay: v);
  void setSelectedLocation(SelectedLocation? v) =>
      state = state.copyWith(selectedLocation: v);
  void addImage(XFile img) {
    state = state.copyWith(images: [
      ...state.images,
      LocalItemImage(file: img),
    ]);
  }

  void removeImage(int index) {
    final img = state.images[index];
    final updated = [...state.images]..removeAt(index);
    if (img is ServerItemImage) {
      state = state.copyWith(
        images: updated,
        deletedServerImages: [...state.deletedServerImages, img.uuid],
      );
    } else {
      state = state.copyWith(images: updated);
    }
  }

  void moveImage(int oldIndex, int newIndex) {
    if (newIndex > oldIndex) newIndex -= 1;
    final updated = [...state.images];
    final item = updated.removeAt(oldIndex);
    updated.insert(newIndex, item);
    state = state.copyWith(images: updated);
  }

  void reset() => state = const ItemFormState();
}

final createItemFormProvider = NotifierProvider<ItemFormNotifier, ItemFormState>(
  ItemFormNotifier.new,
);

class EditItemFormNotifier extends ItemFormNotifier {
  final int itemId;

  EditItemFormNotifier({required this.itemId});

  @override
  ItemFormState build() {
    Future.microtask(loadFromServer);
    return const ItemFormState(isLoading: true);
  }

  Future<void> loadFromServer() async {
    try {
      final item = await AppConfig.wsApi!.getItemEdit(itemId);
      if (item == null) return;
      SearchedLocation? location;
      if (item.city != null) {
        final city = item.city ?? '';
        final postalCode = item.postalCode ?? '';
        final parts = [postalCode, city]..removeWhere((s) => s.isEmpty);
        final name = parts.isEmpty
            ? '${item.lat}, ${item.lng}'
            : parts.join(' ');
        location = SearchedLocation(
          name: name,
          displayName: name,
          lat: item.lat,
          lng: item.lng,
          city: city,
          postalCode: postalCode,
        );
      }
      state = ItemFormState(
        title: item.title,
        description: item.description,
        category: item.category,
        pricePerDay: item.pricePerDay,
        images: item.imageUuids
            .map((uuid) => ServerItemImage(uuid: UuidValue.fromString(uuid)))
            .toList(),
        selectedLocation: location,
      );
    } catch (e) {
      debugPrint('[editItemForm] Failed to load item $itemId: $e');
      state = state.copyWith(isLoading: false, loadError: e.toString());
    }
  }

  @override
  void reset() {
    super.reset();
    loadFromServer();
  }
}

final editItemFormProvider =
    NotifierProvider.family<EditItemFormNotifier, ItemFormState, int>(
  (itemId) => EditItemFormNotifier(itemId: itemId),
);

Future<int?> createItem(CreateItemRequest request) async {
  debugPrint('[createItem] Sending request: ${request.toJson()}');
  final result = await AppConfig.wsApi!.createItem(request);
  debugPrint('[createItem] Response: $result');
  return result;
}

Future<String> uploadImage(int itemId, XFile file, int sortOrder) async {
  final bytes = await file.readAsBytes();
  final data = base64.encode(bytes);
  final request = UploadItemImageRequest(
    data: data,
    filename: file.name,
    sortOrder: sortOrder,
  );
  debugPrint(
    '[uploadImage] Uploading ${file.name} for item $itemId (order: $sortOrder)',
  );
  final result = await AppConfig.wsApi!.uploadItemImage(itemId, request);
  debugPrint('[uploadImage] Response: $result');
  return result!;
}

Future<void> updateItem(
  int itemId,
  UpdateItemRequest request,
) async {
  debugPrint('[updateItem] Sending request: ${request.toJson()}');
  await AppConfig.wsApi!.updateItem(itemId, request);
  debugPrint('[updateItem] Done');
}

Future<void> editItemImages(int itemId, EditItemImagesRequest request) async {
  debugPrint('[editItemImages] Sending request: ${request.toJson()}');
  await AppConfig.wsApi!.editItemImages(itemId, request);
  debugPrint('[editItemImages] Done');
}


