"""Pure domain tests for the Media service. No Docker, no MinIO."""

import re

import pytest

from app.domain.model import (
    ALLOWED_CONTENT_TYPES,
    DomainError,
    assert_can_delete,
    build_object_key,
    extension_for,
    owner_of,
    validate_content_type,
    validate_filename,
    validate_object_key,
)

USER = "11111111-2222-3333-4444-555555555555"


# --- content types -------------------------------------------------------------

def test_allowed_types_pass():
    assert validate_content_type("image/png") == "image/png"
    assert validate_content_type("VIDEO/MP4") == "video/mp4"


def test_content_type_parameters_are_stripped():
    assert validate_content_type("image/jpeg; charset=binary") == "image/jpeg"


def test_disallowed_types_are_rejected():
    for bad in ["text/html", "application/x-httpd-php", "image/svg+xml", ""]:
        with pytest.raises(DomainError):
            validate_content_type(bad)


def test_svg_is_not_allowed():
    """SVG can carry script, so it is deliberately absent from the allow-list."""
    assert "image/svg+xml" not in ALLOWED_CONTENT_TYPES


# --- filenames -----------------------------------------------------------------

def test_filename_required():
    with pytest.raises(DomainError):
        validate_filename("   ")


@pytest.mark.parametrize("bad", ["../../etc/passwd", "a/b.png", "a\\b.png", "x\x00.png"])
def test_path_traversal_filenames_rejected(bad):
    with pytest.raises(DomainError):
        validate_filename(bad)


def test_overlong_filename_rejected():
    with pytest.raises(DomainError):
        validate_filename("x" * 256 + ".png")


# --- extensions ----------------------------------------------------------------

def test_extension_follows_the_content_type_not_the_filename():
    """A .php file declared as image/png must not keep its .php suffix."""
    assert extension_for("payload.php", "image/png") == ".png"


def test_matching_extension_is_preserved():
    assert extension_for("shot.png", "image/png") == ".png"


def test_missing_extension_falls_back_to_content_type():
    assert extension_for("noext", "video/mp4") == ".mp4"


# --- object keys ---------------------------------------------------------------

def test_object_key_shape():
    key = build_object_key(USER, "shot.png", "image/png")
    assert key.startswith(f"{USER}/") and key.endswith(".png")
    assert re.match(rf"^{USER}/[0-9a-f]{{32}}\.png$", key)


def test_object_keys_are_unique_per_upload():
    """Re-uploading the same filename must not overwrite the previous object."""
    a = build_object_key(USER, "shot.png", "image/png")
    b = build_object_key(USER, "shot.png", "image/png")
    assert a != b


def test_object_key_never_contains_the_original_filename():
    assert "payload" not in build_object_key(USER, "payload.php", "image/png")


def test_owner_is_derivable_from_the_key():
    assert owner_of(build_object_key(USER, "a.png", "image/png")) == USER


def test_anonymous_upload_rejected():
    with pytest.raises(DomainError):
        build_object_key("", "a.png", "image/png")


def test_validate_object_key_accepts_generated_keys():
    key = build_object_key(USER, "a.png", "image/png")
    assert validate_object_key(key) == key


@pytest.mark.parametrize("bad", [
    "../secret.png", "/etc/passwd", "", "nested/deep/path.png", "notakey",
    f"{USER}/../../escape.png",
])
def test_validate_object_key_rejects_malformed(bad):
    with pytest.raises(DomainError):
        validate_object_key(bad)


# --- authorisation -------------------------------------------------------------

def test_owner_can_delete():
    key = build_object_key(USER, "a.png", "image/png")
    assert_can_delete(USER, ("BASE_USER",), key)


def test_stranger_cannot_delete():
    key = build_object_key(USER, "a.png", "image/png")
    with pytest.raises(DomainError):
        assert_can_delete("99999999-2222-3333-4444-555555555555", ("BASE_USER",), key)


def test_admin_can_delete_anything():
    key = build_object_key(USER, "a.png", "image/png")
    assert_can_delete("someone-else", ("ADMIN",), key)
