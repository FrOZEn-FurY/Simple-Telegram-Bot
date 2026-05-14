from __future__ import annotations

from django.db import models
from django.utils import timezone


class TimestampedTextModel(models.Model):
    created_at = models.DateTimeField("زمان ایجاد", blank=True, null=True)
    updated_at = models.DateTimeField("آخرین بروزرسانی", blank=True, null=True)

    class Meta:
        abstract = True


class User(TimestampedTextModel):
    telegram_id = models.BigIntegerField("شناسه تلگرام", primary_key=True)
    username = models.CharField("نام کاربری", max_length=255, blank=True, null=True)
    first_name = models.CharField("نام", max_length=255, blank=True, null=True)
    last_name = models.CharField("نام خانوادگی", max_length=255, blank=True, null=True)
    referral_code = models.CharField("کد دعوت", max_length=255, unique=True)
    referred_by = models.ForeignKey(
        "self",
        verbose_name="دعوت‌شده توسط",
        to_field="telegram_id",
        db_column="referred_by",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="invited_users",
    )
    joined_at = models.DateTimeField("زمان عضویت", blank=True, null=True)
    created_at = models.DateTimeField("زمان ساخت", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "users"
        verbose_name = "کاربر"
        verbose_name_plural = "کاربران"

    def __str__(self) -> str:
        name = " ".join(part for part in [self.first_name, self.last_name] if part).strip()
        username = f"@{self.username}" if self.username else "بدون نام کاربری"
        return f"{name or username} ({self.telegram_id})"


class InviteLink(models.Model):
    id = models.AutoField(primary_key=True)
    owner = models.ForeignKey(User, verbose_name="مالک", db_column="owner_telegram_id", to_field="telegram_id", on_delete=models.CASCADE)
    referral_code = models.CharField("کد دعوت", max_length=255, unique=True)
    is_active = models.BooleanField("فعال است؟", default=True)
    created_at = models.DateTimeField("زمان ایجاد", blank=True, null=True)
    revoked_at = models.DateTimeField("زمان غیرفعال‌سازی", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "invite_links"
        verbose_name = "لینک دعوت"
        verbose_name_plural = "لینک‌های دعوت"

    def __str__(self) -> str:
        return f"{self.referral_code} - {self.owner_id}"


class Referral(models.Model):
    id = models.AutoField(primary_key=True)
    inviter = models.ForeignKey(User, verbose_name="دعوت‌کننده", db_column="inviter_telegram_id", to_field="telegram_id", on_delete=models.CASCADE, related_name="referrals_made")
    invited = models.ForeignKey(User, verbose_name="دعوت‌شده", db_column="invited_telegram_id", to_field="telegram_id", on_delete=models.CASCADE, related_name="referral_record")
    created_at = models.DateTimeField("زمان ثبت", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "referrals"
        verbose_name = "رفرال"
        verbose_name_plural = "رفرال‌ها"

    def __str__(self) -> str:
        return f"{self.inviter_id} -> {self.invited_id}"


class RewardPlan(TimestampedTextModel):
    id = models.AutoField(primary_key=True)
    code = models.CharField("کد پلن", max_length=100, unique=True)
    title = models.CharField("عنوان", max_length=255)
    required_referrals = models.PositiveIntegerField("رفرال لازم")
    traffic_limit_mb = models.PositiveIntegerField("حجم به مگابایت", blank=True, null=True)
    description = models.TextField("توضیح", blank=True, null=True)
    is_active = models.BooleanField("فعال است؟", default=True)
    sort_order = models.IntegerField("ترتیب نمایش", default=0)

    class Meta:
        managed = False
        db_table = "reward_plans"
        ordering = ["sort_order", "required_referrals", "id"]
        verbose_name = "پلن پاداش"
        verbose_name_plural = "پلن‌های پاداش"

    def __str__(self) -> str:
        return f"{self.title} ({self.required_referrals} رفرال)"


class ServerLink(TimestampedTextModel):
    STATUS_AVAILABLE = "available"
    STATUS_ASSIGNED = "assigned"
    STATUS_DISABLED = "disabled"
    STATUS_CHOICES = [
        (STATUS_AVAILABLE, "آماده تخصیص"),
        (STATUS_ASSIGNED, "تخصیص داده‌شده"),
        (STATUS_DISABLED, "غیرفعال"),
    ]

    id = models.AutoField(primary_key=True)
    reward_plan = models.ForeignKey(RewardPlan, verbose_name="پلن پاداش", db_column="reward_plan_id", on_delete=models.RESTRICT)
    subscription_url = models.TextField("لینک کانفیگ / اشتراک", unique=True)
    status = models.CharField("وضعیت", max_length=32, choices=STATUS_CHOICES, default=STATUS_AVAILABLE)
    assigned_to = models.ForeignKey(User, verbose_name="تخصیص‌یافته به", db_column="assigned_to_telegram_id", to_field="telegram_id", on_delete=models.SET_NULL, blank=True, null=True)
    assigned_reward_id = models.IntegerField("شناسه پاداش مرتبط", blank=True, null=True)
    assigned_at = models.DateTimeField("زمان تخصیص", blank=True, null=True)
    note = models.TextField("یادداشت", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "server_links"
        ordering = ["status", "reward_plan__sort_order", "id"]
        verbose_name = "لینک سرور"
        verbose_name_plural = "لینک‌های سرور"

    def __str__(self) -> str:
        return f"{self.get_status_display()} - {self.reward_plan} - #{self.id}"

    def save(self, *args, **kwargs):
        if not self.created_at:
            self.created_at = timezone.now()
        self.updated_at = timezone.now()
        super().save(*args, **kwargs)


class UserReward(TimestampedTextModel):
    STATUS_PENDING = "pending"
    STATUS_ISSUED = "issued"
    STATUS_CANCELLED = "cancelled"
    STATUS_REVOKED = "revoked"
    STATUS_CHOICES = [
        (STATUS_PENDING, "در انتظار لینک"),
        (STATUS_ISSUED, "تحویل داده‌شده"),
        (STATUS_CANCELLED, "لغوشده"),
        (STATUS_REVOKED, "باطل‌شده"),
    ]

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, verbose_name="کاربر", db_column="telegram_id", to_field="telegram_id", on_delete=models.CASCADE)
    reward_plan = models.ForeignKey(RewardPlan, verbose_name="پلن", db_column="reward_plan_id", on_delete=models.SET_NULL, blank=True, null=True)
    server_link = models.OneToOneField(ServerLink, verbose_name="لینک سرور", db_column="server_link_id", on_delete=models.SET_NULL, blank=True, null=True)
    subscription_url = models.TextField("لینک تحویل‌شده", blank=True, null=True)
    status = models.CharField("وضعیت", max_length=32, choices=STATUS_CHOICES, default=STATUS_PENDING)
    referral_count_at_claim = models.PositiveIntegerField("تعداد رفرال زمان درخواست", default=0)
    claimed_at = models.DateTimeField("زمان درخواست", blank=True, null=True)
    fulfilled_at = models.DateTimeField("زمان آماده‌شدن", blank=True, null=True)
    delivered_at = models.DateTimeField("زمان ارسال به کاربر", blank=True, null=True)
    delivery_message_id = models.BigIntegerField("شناسه پیام تلگرام", blank=True, null=True)
    admin_note = models.TextField("یادداشت ادمین", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "user_rewards"
        ordering = ["-claimed_at", "-id"]
        verbose_name = "پاداش کاربر"
        verbose_name_plural = "پاداش‌های کاربران"

    def __str__(self) -> str:
        return f"{self.user_id} - {self.reward_plan} - {self.get_status_display()}"


class SupportTicket(TimestampedTextModel):
    STATUS_OPEN = "open"
    STATUS_ANSWERED = "answered"
    STATUS_CLOSED = "closed"
    STATUS_CHOICES = [
        (STATUS_OPEN, "باز"),
        (STATUS_ANSWERED, "پاسخ داده‌شده"),
        (STATUS_CLOSED, "بسته"),
    ]

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, verbose_name="کاربر", db_column="user_telegram_id", to_field="telegram_id", on_delete=models.CASCADE)
    status = models.CharField("وضعیت", max_length=32, choices=STATUS_CHOICES, default=STATUS_OPEN)
    subject = models.CharField("موضوع", max_length=255, blank=True, null=True)
    last_message_at = models.DateTimeField("آخرین پیام", blank=True, null=True)
    closed_at = models.DateTimeField("زمان بسته‌شدن", blank=True, null=True)
    admin_note = models.TextField("یادداشت داخلی", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "support_tickets"
        ordering = ["status", "-last_message_at", "-id"]
        verbose_name = "تیکت پشتیبانی"
        verbose_name_plural = "تیکت‌های پشتیبانی"

    def __str__(self) -> str:
        return f"تیکت #{self.id} - {self.user_id} - {self.get_status_display()}"

    @property
    def user_display(self) -> str:
        return str(self.user)

    def save(self, *args, **kwargs):
        if self.status == self.STATUS_CLOSED and not self.closed_at:
            self.closed_at = timezone.now()
        if self.status != self.STATUS_CLOSED:
            self.closed_at = None
        if not self.created_at:
            self.created_at = timezone.now()
        self.updated_at = timezone.now()
        super().save(*args, **kwargs)


class SupportMessage(TimestampedTextModel):
    SENDER_USER = "user"
    SENDER_ADMIN = "admin"
    SENDER_SYSTEM = "system"
    SENDER_CHOICES = [
        (SENDER_USER, "کاربر"),
        (SENDER_ADMIN, "ادمین"),
        (SENDER_SYSTEM, "سیستم"),
    ]

    id = models.AutoField(primary_key=True)
    ticket = models.ForeignKey(SupportTicket, verbose_name="تیکت", db_column="ticket_id", on_delete=models.CASCADE, related_name="messages")
    sender_type = models.CharField("فرستنده", max_length=32, choices=SENDER_CHOICES, default=SENDER_ADMIN)
    user = models.ForeignKey(User, verbose_name="کاربر", db_column="user_telegram_id", to_field="telegram_id", on_delete=models.CASCADE)
    admin_id = models.IntegerField("شناسه ادمین", blank=True, null=True)
    telegram_message_id = models.BigIntegerField("شناسه پیام ورودی تلگرام", blank=True, null=True)
    delivered_telegram_message_id = models.BigIntegerField("شناسه پیام تحویل‌شده", blank=True, null=True)
    content_type = models.CharField("نوع محتوا", max_length=32, default="text")
    message_text = models.TextField("متن پیام")
    caption = models.TextField("کپشن", blank=True, null=True)
    telegram_file_id = models.CharField("فایل تلگرام", max_length=255, blank=True, null=True)
    media_group_id = models.CharField("گروه رسانه", max_length=255, blank=True, null=True)
    is_read_by_admin = models.BooleanField("خوانده‌شده توسط ادمین؟", default=False)
    is_delivered_to_user = models.BooleanField("به کاربر ارسال شده؟", default=False)
    delivery_attempts = models.PositiveIntegerField("تعداد تلاش ارسال", default=0)
    delivery_error = models.TextField("خطای ارسال", blank=True, null=True)
    delivered_at = models.DateTimeField("زمان تحویل", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "support_messages"
        ordering = ["created_at", "id"]
        verbose_name = "پیام پشتیبانی"
        verbose_name_plural = "پیام‌های پشتیبانی"

    def __str__(self) -> str:
        return f"{self.get_sender_type_display()} - تیکت #{self.ticket_id}"

    def save(self, *args, **kwargs):
        if self.ticket_id and not self.user_id:
            self.user_id = self.ticket.user_id
        if self.sender_type == self.SENDER_ADMIN:
            self.is_read_by_admin = True
            self.is_delivered_to_user = bool(self.delivered_at)
        if not self.content_type:
            self.content_type = "text"
        if not self.created_at:
            self.created_at = timezone.now()
        self.updated_at = timezone.now()
        super().save(*args, **kwargs)


class OutgoingMessage(TimestampedTextModel):
    STATUS_PENDING = "pending"
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_PENDING, "در صف ارسال"),
        (STATUS_SENT, "ارسال‌شده"),
        (STATUS_FAILED, "ناموفق"),
        (STATUS_CANCELLED, "لغوشده"),
    ]

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, verbose_name="کاربر", db_column="user_telegram_id", to_field="telegram_id", on_delete=models.CASCADE)
    source_type = models.CharField("منبع", max_length=64, default="admin")
    source_id = models.IntegerField("شناسه منبع", blank=True, null=True)
    message_text = models.TextField("متن پیام")
    status = models.CharField("وضعیت", max_length=32, choices=STATUS_CHOICES, default=STATUS_PENDING)
    attempts = models.PositiveIntegerField("تعداد تلاش", default=0)
    max_attempts = models.PositiveIntegerField("حداکثر تلاش", default=5)
    last_error = models.TextField("آخرین خطا", blank=True, null=True)
    scheduled_at = models.DateTimeField("زمان‌بندی ارسال", blank=True, null=True)
    sent_at = models.DateTimeField("زمان ارسال", blank=True, null=True)
    telegram_message_id = models.BigIntegerField("شناسه پیام تلگرام", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "outgoing_messages"
        ordering = ["status", "scheduled_at", "-id"]
        verbose_name = "پیام خروجی"
        verbose_name_plural = "پیام‌های خروجی"

    def __str__(self) -> str:
        return f"پیام به {self.user_id} - {self.get_status_display()}"

    def save(self, *args, **kwargs):
        if not self.source_type:
            self.source_type = "admin"
        if not self.created_at:
            self.created_at = timezone.now()
        self.updated_at = timezone.now()
        super().save(*args, **kwargs)


class Description(TimestampedTextModel):
    id = models.AutoField(primary_key=True)
    slug = models.SlugField("شناسه یکتا", max_length=100, unique=True, allow_unicode=True)
    title = models.CharField("عنوان", max_length=255)
    body = models.TextField("متن توضیحات")
    is_active = models.BooleanField("فعال است؟", default=True)
    sort_order = models.IntegerField("ترتیب نمایش", default=0)

    class Meta:
        managed = False
        db_table = "descriptions"
        ordering = ["sort_order", "id"]
        verbose_name = "توضیح"
        verbose_name_plural = "توضیحات"

    def __str__(self) -> str:
        return self.title

    def save(self, *args, **kwargs):
        if not self.created_at:
            self.created_at = timezone.now()
        self.updated_at = timezone.now()
        super().save(*args, **kwargs)


class BotSetting(models.Model):
    key = models.CharField("کلید", max_length=100, primary_key=True)
    value = models.TextField("مقدار", blank=True, null=True)
    description = models.TextField("توضیح", blank=True, null=True)
    updated_at = models.DateTimeField("آخرین بروزرسانی", blank=True, null=True)

    class Meta:
        managed = False
        db_table = "bot_settings"
        verbose_name = "تنظیم ربات"
        verbose_name_plural = "تنظیمات ربات"

    def __str__(self) -> str:
        return self.key

    def save(self, *args, **kwargs):
        self.updated_at = timezone.now()
        super().save(*args, **kwargs)
