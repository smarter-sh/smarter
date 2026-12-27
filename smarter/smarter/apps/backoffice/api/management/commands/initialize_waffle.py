"""
``manage.py initialize_waffle``: create the platform's Waffle switches, and delete those that it no longer uses.

A Waffle switch is a setting that an administrator turns on or off in the Django admin while the platform runs, e.g. to
log one app's debug messages. ``manage.py initialize_platform`` runs the command, so each deployment brings the switches
in the database in line with the code.
"""

from django.core.management import call_command
from waffle.models import Switch

from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.django.waffle import SmarterWaffleSwitch, SmarterWaffleSwitches


# pylint: disable=E1101
class Command(SmarterCommand):
    """
    Make the switches in the database match :class:`~smarter.lib.django.waffle.SmarterWaffleSwitches`.

    - A switch that is missing is created, with its default state and its description.
    - A switch that exists keeps its state, which an administrator may have changed. Only its description is updated.
    - A switch that the code no longer defines is deleted.
    - In the local environment, ``ENABLE_REACTAPP_DEBUG_MODE`` is turned on.

    .. code-block:: console

        python manage.py initialize_waffle
        python manage.py initialize_waffle --reset   # also return every switch to its default state
    """

    def add_arguments(self, parser):
        """
        Add the ``--reset`` option.

        :param parser: The command's argument parser.
        """
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Set every switch to its default, discarding changes made in Django admin.",
        )

    def handle(self, *args, **options):
        """
        Create, update and delete the switches, and print what was done to each.

        :param args: Unused.
        :param options: The parsed options: ``reset``.
        """
        waffle_switches = SmarterWaffleSwitches()
        reset = options.get("reset", False)

        def verify_switch(switch_name):
            """
            Create a switch if it is missing, or else update its description and, with ``--reset``, its state.

            :param switch_name: The switch's name.
            """
            if not Switch.objects.filter(name=switch_name).exists():
                switch_defaults: SmarterWaffleSwitch = waffle_switches.switches[switch_name]  # type: ignore
                if switch_defaults.default:
                    call_command("waffle_switch", switch_name, "on", "--create")
                else:
                    call_command("waffle_switch", switch_name, "off", "--create")
                switch = Switch.objects.get(name=switch_name)
                switch.note = switch_defaults.comment
                switch.save()
                print(f"Created switch {switch_name}")
            else:
                switch = Switch.objects.get(name=switch_name)
                if switch.note != waffle_switches.switches[switch_name].comment:  # type: ignore
                    switch.note = waffle_switches.switches[switch_name].comment  # type: ignore
                    switch.save()
                    print(f"Updated comment for switch {switch_name}")
                if reset and switch.active != waffle_switches.switches[switch_name].default:  # type: ignore
                    state = "on" if waffle_switches.switches[switch_name].default else "off"  # type: ignore
                    call_command("waffle_switch", switch_name, state)
                    print(f"Reset switch {switch_name} to {state}")
                print(f"Verified switch {switch_name}")

        self.handle_begin()

        smarter_switches = SmarterWaffleSwitches().all.copy()

        for switch_name in smarter_switches:
            verify_switch(switch_name)

        existing_switches = Switch.objects.all()
        for switch in existing_switches:
            if switch.name not in smarter_switches:
                self.stdout.write(self.style.NOTICE(f"Deleting orphaned switch {switch.name}."))
                switch.delete()

        if smarter_settings.environment == SmarterEnvironments.LOCAL:
            call_command("waffle_switch", SmarterWaffleSwitches.ENABLE_REACTAPP_DEBUG_MODE, "on")

        self.handle_completed_success()
