# pylint: disable=all
"""Copy each API key's tags between its JSON list and the table of API keys' tags."""

from django.db import migrations
from django.utils.text import slugify
from knox import crypto

TAG_MAX_LENGTH = 100


def tag_names(value):
    """The tag names of a key's JSON value, stripped and cut to a tag's length: none if it isn't a list."""
    if not isinstance(value, list):
        return []
    names = []
    for item in value:
        if item is None:
            continue
        name = str(item).strip()[:TAG_MAX_LENGTH]
        if name:
            names.append(name)
    return names


def unique_slug(Tag, name):
    """A slug that no tag has: the name's, with a number after it if it is taken, as taggit does."""
    base = slugify(name, allow_unicode=True) or "tag"
    base = base[:TAG_MAX_LENGTH]
    slug = base
    number = 0
    while Tag.objects.filter(slug=slug).exists():
        number += 1
        suffix = f"_{number}"
        slug = base[: TAG_MAX_LENGTH - len(suffix)] + suffix
    return slug


def get_tag(Tag, name):
    """The tag with the name, whatever its case, as TAGGIT_CASE_INSENSITIVE has it, or a new one."""
    tag = Tag.objects.filter(name=name).first()
    if tag is None:
        tag = Tag.objects.filter(name__iexact=name).first()
    if tag is None:
        tag = Tag.objects.create(name=name, slug=unique_slug(Tag, name))
    return tag


def repair_empty_digest(AuthToken, SmarterAuthToken):
    """
    Give a digest to the key that has none.

    Applying a manifest used to save a new key with an empty digest, its primary key, so there is at most one. No tag
    could refer to it. It could never authenticate a request, and still can't: nobody has the new digest's token.

    A key is a row of knox's table and a row of Smarter's, whose primary key refers to it. So the new knox row is
    written first, then the key refers to it, and then the old one is deleted.
    """
    auth_token = AuthToken.objects.filter(pk="").first()
    if auth_token is None:
        return
    created = auth_token.created
    digest = crypto.hash_token(crypto.create_token_string())
    auth_token.pk = digest
    auth_token.save(force_insert=True)
    # created is set to now by every insert.
    AuthToken.objects.filter(pk=digest).update(created=created)
    SmarterAuthToken.objects.filter(pk="").update(authtoken_ptr_id=digest)
    AuthToken.objects.filter(pk="").delete()


def forward(apps, schema_editor):
    SmarterAuthToken = apps.get_model("drf", "SmarterAuthToken")
    SmarterAuthTokenTag = apps.get_model("drf", "SmarterAuthTokenTag")
    Tag = apps.get_model("taggit", "Tag")
    repair_empty_digest(apps.get_model("knox", "AuthToken"), SmarterAuthToken)
    for pk, value in SmarterAuthToken.objects.values_list("pk", "tags"):
        for name in tag_names(value):
            tag = get_tag(Tag, name)
            SmarterAuthTokenTag.objects.get_or_create(content_object_id=pk, tag=tag)


def reverse(apps, schema_editor):
    SmarterAuthToken = apps.get_model("drf", "SmarterAuthToken")
    SmarterAuthTokenTag = apps.get_model("drf", "SmarterAuthTokenTag")
    tags: dict[str, list[str]] = {}
    rows = SmarterAuthTokenTag.objects.order_by("tag__name").values_list("content_object_id", "tag__name")
    for pk, name in rows:
        tags.setdefault(pk, []).append(name)
    for pk, names in tags.items():
        SmarterAuthToken.objects.filter(pk=pk).update(tags=names)
    SmarterAuthTokenTag.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("drf", "0008_smarterauthtokentag"),
    ]

    operations = [
        migrations.RunPython(forward, reverse),
    ]
