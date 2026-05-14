from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    BotSetting,
    Description,
    InviteLink,
    OutgoingMessage,
    Referral,
    RewardPlan,
    ServerLink,
    SupportMessage,
    SupportTicket,
    User,
    UserReward,
)

admin.site.site_header = "پنل مدیریت ربات VPN"
admin.site.site_title = "مدیریت ربات VPN"
admin.site.index_title = "داشبورد مدیریت"


class ReadOnlyWhenAssignedMixin:
    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj and getattr(obj, "status", None) == "assigned":
            fields.extend(["reward_plan", "subscription_url", "assigned_to", "assigned_reward_id", "assigned_at"])
        return tuple(dict.fromkeys(fields))


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("telegram_id", "display_name", "username_link", "referral_code", "referral_count", "joined_at")
    search_fields = ("telegram_id", "username", "first_name", "last_name", "referral_code")
    list_filter = ("joined_at",)
    readonly_fields = ("telegram_id", "referral_code", "joined_at", "updated_at", "referral_count")
    ordering = ("-joined_at",)

    @admin.display(description="نام")
    def display_name(self, obj: User) -> str:
        return " ".join(part for part in [obj.first_name, obj.last_name] if part) or "-"

    @admin.display(description="نام کاربری")
    def username_link(self, obj: User) -> str:
        if not obj.username:
            return "-"
        return format_html('<a href="https://t.me/{}" target="_blank">@{}</a>', obj.username, obj.username)

    @admin.display(description="تعداد رفرال")
    def referral_count(self, obj: User) -> int:
        return Referral.objects.filter(inviter_id=obj.telegram_id).count()


@admin.register(InviteLink)
class InviteLinkAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "referral_code", "is_active", "revoked_at")
    list_filter = ("is_active", )
    search_fields = ("owner__telegram_id", "owner__username", "referral_code")
    actions = ("activate_links", "deactivate_links")

    @admin.action(description="فعال کردن لینک‌های انتخاب‌شده")
    def activate_links(self, request, queryset):
        updated = queryset.update(is_active=True, revoked_at=None)
        self.message_user(request, f"{updated} لینک فعال شد.", messages.SUCCESS)

    @admin.action(description="غیرفعال کردن لینک‌های انتخاب‌شده")
    def deactivate_links(self, request, queryset):
        updated = queryset.update(is_active=False, revoked_at=timezone.now())
        self.message_user(request, f"{updated} لینک غیرفعال شد.", messages.WARNING)


@admin.register(Referral)
class ReferralAdmin(admin.ModelAdmin):
    list_display = ("id", "inviter", "invited", )
    search_fields = ("inviter__telegram_id", "inviter__username", "invited__telegram_id", "invited__username")
    readonly_fields = ("id", "inviter", "invited", )
    ordering = ("-created_at",)

    def has_add_permission(self, request):
        return False


@admin.register(RewardPlan)
class RewardPlanAdmin(admin.ModelAdmin):
    list_display = ("title", "code", "required_referrals", "traffic_limit_mb", "is_active", "sort_order", "available_links")
    list_editable = ("is_active", "sort_order")
    list_filter = ("is_active",)
    search_fields = ("code", "title", "description")
    ordering = ("sort_order", "required_referrals")

    @admin.display(description="لینک آماده")
    def available_links(self, obj: RewardPlan) -> int:
        return ServerLink.objects.filter(reward_plan=obj, status=ServerLink.STATUS_AVAILABLE).count()


class ServerLinkForm(forms.ModelForm):
    class Meta:
        model = ServerLink
        fields = "__all__"
        widgets = {
            "subscription_url": forms.Textarea(attrs={"rows": 4}),
            "note": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status")
        assigned_to = cleaned.get("assigned_to")
        if status == ServerLink.STATUS_AVAILABLE and assigned_to:
            raise forms.ValidationError("لینک آماده نباید کاربر تخصیص‌یافته داشته باشد.")
        return cleaned


@admin.register(ServerLink)
class ServerLinkAdmin(ReadOnlyWhenAssignedMixin, admin.ModelAdmin):
    form = ServerLinkForm
    list_display = ("id", "reward_plan", "status", "assigned_to", "assigned_at", "short_link", )
    list_filter = ("status", "reward_plan", )
    search_fields = ("subscription_url", "assigned_to__telegram_id", "assigned_to__username", "note")
    readonly_fields = ("assigned_to", "assigned_reward_id", "assigned_at", "updated_at")
    list_per_page = 50
    actions = ("mark_available", "mark_disabled")

    @admin.display(description="لینک")
    def short_link(self, obj: ServerLink) -> str:
        text = obj.subscription_url or ""
        return text if len(text) <= 70 else text[:67] + "..."

    @admin.action(description="علامت‌گذاری به عنوان آماده تخصیص")
    def mark_available(self, request, queryset):
        queryset = queryset.filter(assigned_to__isnull=True)
        updated = queryset.update(status=ServerLink.STATUS_AVAILABLE, updated_at=timezone.now())
        self.message_user(request, f"{updated} لینک آماده تخصیص شد.", messages.SUCCESS)

    @admin.action(description="غیرفعال کردن لینک‌های انتخاب‌شده")
    def mark_disabled(self, request, queryset):
        updated = queryset.exclude(status=ServerLink.STATUS_ASSIGNED).update(status=ServerLink.STATUS_DISABLED, updated_at=timezone.now())
        self.message_user(request, f"{updated} لینک غیرفعال شد.", messages.WARNING)


@admin.register(UserReward)
class UserRewardAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "reward_plan", "status", "server_link", "referral_count_at_claim", "claimed_at", "fulfilled_at", "delivered_at")
    list_filter = ("status", "reward_plan", "claimed_at", "fulfilled_at", "delivered_at")
    search_fields = ("user__telegram_id", "user__username", "subscription_url", "admin_note")
    readonly_fields = ("user", "reward_plan", "server_link", "subscription_url", "referral_count_at_claim", "claimed_at", "fulfilled_at", "delivered_at", "delivery_message_id", "updated_at")
    ordering = ("status", "-claimed_at")


class SupportMessageInline(admin.TabularInline):
    model = SupportMessage
    extra = 1
    fields = ("sender_type", "message_text", "is_read_by_admin", "is_delivered_to_user", "delivery_error", )
    readonly_fields = ("is_delivered_to_user", "delivery_error", )
    ordering = ("id",)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.method == "GET":
            ids = list(qs.filter(sender_type=SupportMessage.SENDER_USER, is_read_by_admin=False).values_list("id", flat=True))
            if ids:
                SupportMessage.objects.filter(id__in=ids).update(is_read_by_admin=True, updated_at=timezone.now())
        return qs


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "status", "subject", "unread_count", "last_message_at", )
    list_filter = ("status", "last_message_at")
    search_fields = ("id", "user__telegram_id", "user__username", "subject", "admin_note", "messages__message_text")
    readonly_fields = ("updated_at", "last_message_at", "closed_at")
    inlines = [SupportMessageInline]
    ordering = ("status", "-last_message_at")
    actions = ("mark_open", "mark_answered", "close_tickets")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user").annotate(
            unread_messages=Count("messages", filter=Q(messages__sender_type=SupportMessage.SENDER_USER, messages__is_read_by_admin=False))
        )

    @admin.display(description="پیام خوانده‌نشده")
    def unread_count(self, obj: SupportTicket) -> int:
        return getattr(obj, "unread_messages", 0)

    def save_model(self, request, obj, form, change):
        if not obj.created_at:
            obj.created_at = timezone.now()
        obj.updated_at = timezone.now()
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in instances:
            if isinstance(obj, SupportMessage):
                if not obj.sender_type:
                    obj.sender_type = SupportMessage.SENDER_ADMIN
                if obj.sender_type == SupportMessage.SENDER_ADMIN:
                    obj.admin_id = request.user.id
                    obj.is_read_by_admin = True
                    obj.is_delivered_to_user = False
                if obj.ticket_id and not obj.user_id:
                    obj.user_id = obj.ticket.user_id
                if not obj.content_type:
                    obj.content_type = "text"
                if not obj.created_at:
                    obj.created_at = timezone.now()
                obj.updated_at = timezone.now()
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()

        ticket = form.instance
        last_message = SupportMessage.objects.filter(ticket=ticket).order_by("-created_at", "-id").first()
        if last_message:
            ticket.last_message_at = last_message.created_at
            if last_message.sender_type == SupportMessage.SENDER_ADMIN and ticket.status != SupportTicket.STATUS_CLOSED:
                ticket.status = SupportTicket.STATUS_ANSWERED
            ticket.updated_at = timezone.now()
            ticket.save(update_fields=["last_message_at", "status", "updated_at", "closed_at"])

    @admin.action(description="باز کردن تیکت‌ها")
    def mark_open(self, request, queryset):
        updated = queryset.update(status=SupportTicket.STATUS_OPEN, closed_at=None, updated_at=timezone.now())
        self.message_user(request, f"{updated} تیکت باز شد.", messages.SUCCESS)

    @admin.action(description="علامت‌گذاری به عنوان پاسخ داده‌شده")
    def mark_answered(self, request, queryset):
        updated = queryset.update(status=SupportTicket.STATUS_ANSWERED, updated_at=timezone.now())
        self.message_user(request, f"{updated} تیکت پاسخ داده‌شده شد.", messages.SUCCESS)

    @admin.action(description="بستن تیکت‌ها")
    def close_tickets(self, request, queryset):
        updated = queryset.update(status=SupportTicket.STATUS_CLOSED, closed_at=timezone.now(), updated_at=timezone.now())
        self.message_user(request, f"{updated} تیکت بسته شد.", messages.WARNING)


@admin.register(SupportMessage)
class SupportMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "ticket", "sender_type", "user", "is_read_by_admin", "is_delivered_to_user", "delivery_attempts", )
    list_filter = ("sender_type", "is_read_by_admin", "is_delivered_to_user", )
    search_fields = ("ticket__id", "user__telegram_id", "user__username", "message_text", "delivery_error")
    readonly_fields = ("delivered_telegram_message_id", "delivery_attempts", "delivery_error", "delivered_at", "updated_at")
    list_per_page = 50

    def save_model(self, request, obj, form, change):
        if obj.sender_type == SupportMessage.SENDER_ADMIN:
            obj.admin_id = request.user.id
            obj.is_read_by_admin = True
            obj.is_delivered_to_user = False if not obj.delivered_at else obj.is_delivered_to_user
        if obj.ticket_id and not obj.user_id:
            obj.user_id = obj.ticket.user_id
        if not obj.created_at:
            obj.created_at = timezone.now()
        obj.updated_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(OutgoingMessage)
class OutgoingMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "source_type", "status", "scheduled_at", "attempts", "sent_at", )
    list_filter = ("status", "source_type", "scheduled_at", "sent_at")
    search_fields = ("user__telegram_id", "user__username", "message_text", "last_error")
    readonly_fields = ("attempts", "last_error", "sent_at", "telegram_message_id", "updated_at")
    actions = ("cancel_messages", "retry_failed_messages")

    def save_model(self, request, obj, form, change):
        if not obj.source_type:
            obj.source_type = "admin"
        if not obj.created_at:
            obj.created_at = timezone.now()
        obj.updated_at = timezone.now()
        super().save_model(request, obj, form, change)

    @admin.action(description="لغو پیام‌های انتخاب‌شده")
    def cancel_messages(self, request, queryset):
        updated = queryset.filter(status=OutgoingMessage.STATUS_PENDING).update(status=OutgoingMessage.STATUS_CANCELLED, updated_at=timezone.now())
        self.message_user(request, f"{updated} پیام لغو شد.", messages.WARNING)

    @admin.action(description="تلاش مجدد برای پیام‌های ناموفق")
    def retry_failed_messages(self, request, queryset):
        updated = queryset.filter(status=OutgoingMessage.STATUS_FAILED).update(status=OutgoingMessage.STATUS_PENDING, last_error=None, updated_at=timezone.now())
        self.message_user(request, f"{updated} پیام دوباره در صف ارسال قرار گرفت.", messages.SUCCESS)


@admin.register(Description)
class DescriptionAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "is_active", "sort_order", "updated_at")
    list_editable = ("is_active", "sort_order")
    list_filter = ("is_active",)
    search_fields = ("slug", "title", "body")
    prepopulated_fields = {"slug": ("title",)}
    fields = ("slug", "title", "body", "is_active", "sort_order", "updated_at")
    readonly_fields = ("updated_at",)

    def save_model(self, request, obj, form, change):
        if not obj.created_at:
            obj.created_at = timezone.now()
        obj.updated_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(BotSetting)
class BotSettingAdmin(admin.ModelAdmin):
    list_display = ("key", "short_value", "updated_at")
    search_fields = ("key", "value", "description")
    readonly_fields = ("updated_at",)

    @admin.display(description="مقدار")
    def short_value(self, obj: BotSetting) -> str:
        value = obj.value or ""
        return value if len(value) <= 80 else value[:77] + "..."


# Keep this model visible for debugging and delivery tracking, but most replies should be made from the ticket page.
