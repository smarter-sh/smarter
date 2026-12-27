"""
Signals: the events in the life of a credential, which Smarter logs so that an operator can trace them.

When a password has to be replaced after an incident, somebody asks when it was changed, and when it was used. The app
sends a Django signal for each such event, and :mod:`smarter.apps.core.secret.receivers` writes it to the log. Another
app can connect a receiver of its own.

**What it provides**

- **Events of the model**: :data:`secret_created`, :data:`secret_edited`, :data:`secret_accessed` and
  :data:`secret_deleted`. They are sent for every :class:`~smarter.apps.core.secret.models.Secret`, regardless of
  which code saves it, reads its value or deletes it.
- **Events of the transformer**: :data:`secret_initializing`, :data:`secret_ready`, :data:`secret_saved` and
  :data:`secret_updated`.
  :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer`, which applies a Secret's
  manifest, sends them.
- **The manifest broker**: :data:`broker_ready`.

**How it works**

For example, a user applies the manifest of a new Secret, ``crm_api_key``:

1. The transformer sends :data:`secret_initializing`, and then :data:`secret_ready`, because it has a valid manifest.
2. The model sends :data:`secret_created` when the row is inserted. The transformer saves the row once more, with its
   tags, so :data:`secret_edited` follows, and then :data:`secret_saved`.
3. Later, a service that calls the CRM system reads the value, and the model sends :data:`secret_accessed`.

**Rules**

- No signal has an argument for the value. A receiver that gets a Secret or a transformer can read the value from it,
  and must not log it.
- The ``secret`` argument is a Secret in the events of the model, and a SecretTransformer in those of the transformer.
  :data:`secret_deleted` has the Secret's id and name instead, because the row is gone.
"""

from django.dispatch import Signal

secret_initializing = Signal()
"""
Sent when a transformer is created, before it has looked for the Secret or checked the manifest.

The sender is the class :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer`. The Secret
may not exist, and the transformer may still raise an error, so the signal is useful only for tracing.

**Arguments**

- ``secret_name`` (str): the name of the Secret, or None if the transformer was created without a name.
- ``user_profile`` (UserProfile): the user on whose behalf the transformer works.
"""


secret_created = Signal()
"""
Sent when a new Secret has been saved, i.e. when Smarter has received a credential that it didn't have.

The sender is the Secret class, whose ``save()`` method sends it, whether the Secret comes from a manifest, the web
console, a management command or another app.

**Arguments**

- ``secret`` (Secret): the new Secret.
"""


secret_edited = Signal()
"""
Sent when an existing Secret has been saved, for example with a new password or a new name.

The sender is the Secret class, whose ``save()`` method sends it. It doesn't say what changed, and is also sent if
nothing did. Applying a manifest saves the Secret more than once, so one command can cause several of these signals.
Reading the value isn't an edit.

**Arguments**

- ``secret`` (Secret): the Secret.
"""


secret_ready = Signal()
"""
Sent when a new transformer has a valid manifest, or has found the stored Secret.

The sender is the class :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer`. A manifest
that is being applied for the first time is ready before its Secret has been saved, so don't assume that a row exists.

**Arguments**

- ``secret`` (SecretTransformer): the transformer. Its ``secret`` property is the Secret, or None.
"""


secret_deleted = Signal()
"""
Sent when a Secret has been deleted, by a manifest command, the web console, the Django admin or any other code.

The sender is the Secret class. The receiver of Django's ``post_delete`` in :mod:`smarter.apps.core.secret.receivers`
sends it, so it is also sent for each Secret that is deleted in bulk or together with its owner. If the deletion is
part of a transaction, that transaction can still be rolled back.

**Arguments**

- ``secret_id`` (int): the primary key that the Secret had.
- ``secret_name`` (str): the name of the Secret.
"""

secret_accessed = Signal()
"""
Sent each time that the platform decrypts a Secret's value, before the value is returned.

The sender is the Secret class, whose :meth:`~smarter.apps.core.secret.models.Secret.get_secret` method sends it. This
includes reads that don't change ``last_accessed``, so the log contains more reads than that field shows. The signal
doesn't say who read the value, or for what purpose.

**Arguments**

- ``secret`` (Secret): the Secret.
- ``user_profile`` (UserProfile): the owner of the Secret, who isn't necessarily the user who caused the read.
"""

secret_saved = Signal()
"""
Sent when a transformer has saved a Secret and its tags, which is the last step of applying a manifest.

The sender is the class :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer`.

**Arguments**

- ``secret`` (SecretTransformer): the transformer. Its ``secret`` property is the saved Secret.
- ``user_profile`` (UserProfile): the user who applied the manifest.
"""

secret_updated = Signal()
"""
Sent when a transformer has copied a manifest's values, including the credential, to an existing Secret.

The sender is the class :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer`. When a
manifest is applied, :data:`secret_saved` follows. A new Secret sends :data:`secret_created` instead.

**Arguments**

- ``secret`` (SecretTransformer): the transformer. Its ``secret`` property is the updated Secret.
- ``user_profile`` (UserProfile): the user who applied the manifest.
"""

broker_ready = Signal()
"""
Reserved for a Secret broker that has what it needs to carry out a command.

Nothing sends it.

The other apps that have manifests define the same signal, and their brokers send it from their ``ready`` property.
:class:`~smarter.apps.core.secret.manifest.brokers.secret.SAMSecretBroker` doesn't. Use :data:`secret_ready` to learn
that a Secret can be read or saved.

**Arguments**

- ``broker`` (SAMSecretBroker): the broker that is ready.
"""
