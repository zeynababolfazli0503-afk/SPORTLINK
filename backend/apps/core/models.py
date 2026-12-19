"""Unmanaged Django ORM models mapping existing core, geography, file, and settings tables."""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone


class StoredFilePurpose(models.TextChoices):
    MANAGEMENT_DOCUMENT = "management_document", "Management Document"
    REPORT_EVIDENCE = "report_evidence", "Report Evidence"
    AVATAR = "avatar", "Avatar"
    CLUB_IMAGE = "club_image", "Club Image"


class City(models.Model):
    id = models.SmallAutoField(primary_key=True)
    name = models.TextField(unique=True)
    slug = models.TextField(unique=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        managed = False
        db_table = "cities"
        ordering = ["id"]

    def __str__(self) -> str:
        return self.name


class Neighborhood(models.Model):
    id = models.SmallAutoField(primary_key=True)
    city = models.ForeignKey(
        City,
        on_delete=models.RESTRICT,
        db_column="city_id",
        related_name="neighborhoods",
    )
    name = models.TextField()
    slug = models.TextField()
    display_order = models.SmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        managed = False
        db_table = "neighborhoods"
        ordering = ["display_order", "id"]

    def __str__(self) -> str:
        return self.name


class ClubType(models.Model):
    id = models.SmallAutoField(primary_key=True)
    name = models.TextField(unique=True)
    slug = models.TextField(unique=True)
    display_order = models.SmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "club_types"
        ordering = ["display_order", "id"]

    def __str__(self) -> str:
        return self.name


class StoredFile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    storage_key = models.TextField(unique=True)
    original_filename = models.TextField()
    mime_type = models.TextField()
    size_bytes = models.BigIntegerField()
    purpose = models.TextField(choices=StoredFilePurpose.choices)
    uploaded_by_user = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="uploaded_by_user_id",
        related_name="uploaded_files",
    )
    is_private = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        managed = False
        db_table = "stored_files"

    def __str__(self) -> str:
        return f"{self.purpose}:{self.original_filename}"


class PlatformSetting(models.Model):
    id = models.SmallIntegerField(primary_key=True, default=1)
    site_notice = models.CharField(max_length=500)
    allow_club_registration = models.BooleanField(default=True)
    session_timeout_minutes = models.SmallIntegerField(default=30)
    notification_sound_enabled = models.BooleanField(default=False)
    updated_by_user = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="updated_by_user_id",
        related_name="updated_platform_settings",
    )
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        managed = False
        db_table = "platform_settings"

    def __str__(self) -> str:
        return f"PlatformSetting(id={self.id})"
