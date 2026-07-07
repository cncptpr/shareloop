from src.ws.dispatcher import WsDispatcher


def register_all(disp: WsDispatcher):
    from . import items, ratings, renting, users

    disp.register_all({
        "items:featured": items.handle_featured_items,
        "items:search": items.handle_search_items,
        "items:create": items.handle_create_item,
        "items:get": items.handle_get_item,
        "items:update": items.handle_update_item,
        "items:delete": items.handle_delete_item,
        "items:booked-dates": items.handle_get_booked_dates,
        "items:get-edit": items.handle_get_item_edit,
        "items:images:upload": items.handle_upload_item_image,
        "items:images:edit": items.handle_edit_item_images,
        "rent-requests:create": renting.handle_create_rent_request,
        "rent-requests:list": renting.handle_list_rent_requests,
        "rent-requests:get": renting.handle_get_rent_request,
        "rent-requests:mark-read": renting.handle_mark_rent_request_read,
        "rent-requests:messages:send": renting.handle_send_message,
        "rent-requests:offers:create": renting.handle_create_offer,
        "offers:accept": renting.handle_accept_offer,
        "rent-requests:confirm-borrow": renting.handle_confirm_borrow,
        "rent-requests:confirm-return": renting.handle_confirm_return,
        "ratings:user:submit": ratings.handle_submit_user_rating,
        "ratings:item:submit": ratings.handle_submit_item_rating,
        "users:profile:get": users.handle_get_user_profile,
        "users:profile:update": users.handle_update_user_profile,
        "users:items": users.handle_get_user_items,
        "users:ratings": users.handle_get_user_ratings,
        "users:follow": users.handle_follow_user,
        "users:unfollow": users.handle_unfollow_user,
        "users:avatar:upload": users.handle_upload_avatar,
        "users:avatar:delete": users.handle_delete_avatar,
    })
