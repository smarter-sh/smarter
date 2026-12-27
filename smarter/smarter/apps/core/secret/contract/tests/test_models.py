"""Test :mod:`smarter.apps.core.secret.contract.models`."""

from smarter.apps.core.account.serializers import user_can_delete
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.secret.contract.models import SecretApiSecret
from smarter.apps.core.secret.serializers import SecretSerializer
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.lib import json

VALUE = "not-a-real-secret-value"


class TestSecretContractModels(TestAccountMixin):
    """
    Test that the Secret contract's model produces the output of the serializer that it replaces.

    Each test uses a Secret of the account's admin with a known value. The tests compare the model's JSON with the
    serializer's, and check that the value is never part of it and that ``canDelete`` depends on the user who asks.
    """

    def setUp(self):
        super().setUp()
        self.secret = secret_factory(self.user_profile, "test_secret_contract_models", "A test secret.", VALUE)
        self.addCleanup(self.secret.delete)

    def test_secret_is_the_serializers_output(self):
        model = SecretApiSecret.from_model(self.secret)
        self.assertEqual(
            model.model_dump(mode="json"), json.loads(json.dumps(SecretSerializer(self.secret).data, default=str))
        )

    def test_value_is_never_returned(self):
        data = json.dumps(SecretApiSecret.from_model(self.secret, self.admin_user).model_dump(mode="json"))
        self.assertNotIn(VALUE, data)
        self.assertNotIn("encrypted", data.lower())

    def test_can_delete_is_the_users(self):
        self.assertEqual(
            SecretApiSecret.from_model(self.secret, self.admin_user).can_delete,
            user_can_delete(self.secret, "Secret", self.admin_user),
        )
        self.assertIs(SecretApiSecret.from_model(self.secret, self.non_admin_user).can_delete, False)
