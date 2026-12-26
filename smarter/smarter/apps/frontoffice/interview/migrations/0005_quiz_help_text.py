"""Name requireSignIn in the help text of Interview.quiz (issue #1320).

The database does not change.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    """Alter the help text of Interview.quiz."""

    dependencies = [
        ("interview", "0004_quote"),
    ]

    operations = [
        migrations.AlterField(
            model_name="interview",
            name="quiz",
            field=models.JSONField(
                blank=True,
                help_text="The rules of a quiz: passingScore, showAnswers, maxAttempts, requireSignIn and timeLimitMinutes. Null for a survey.",
                null=True,
            ),
        ),
    ]
