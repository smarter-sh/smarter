"""
Find the strings in a module's code that name an app: a model's label, or a dotted path.

The guards of the layers, :mod:`smarter.tests.test_core_layering` and :mod:`smarter.tests.test_lib_layering`, use this
module. An app depends on a model that it names in a string, e.g. ``"provider.Provider"``, as much as on one that it
imports, but no tool notices when the model is renamed.
"""

import ast
import re
from collections.abc import Iterable

from django.apps import apps

MODEL_LABEL_PATTERN = re.compile(r"(\w+)\.[A-Z]\w*")
"""
A model's label, e.g. ``provider.Provider``.

``(\\w+)`` is the app's label, which the pattern captures. ``[A-Z]\\w*`` is the model's name, which starts with a
capital letter.
"""


def is_inside(module: str, packages: Iterable[str]) -> bool:
    """
    Return whether a dotted module name is one of some packages, or inside one.

    :param module: A module's dotted name, e.g. ``smarter.apps.core.drf.models``.
    :param packages: Packages' dotted names, e.g. ``("smarter.apps.core.drf",)``.
    :returns: True if the module is in one of them.
    """
    for package in packages:
        if module == package:
            return True
        if module.startswith(package + "."):
            return True
    return False


def app_labels(packages: Iterable[str]) -> set[str]:
    """
    Return the labels of the installed apps that are inside some packages.

    :param packages: Packages' dotted names, e.g. ``("smarter.apps.backoffice",)``.
    :returns: The labels, e.g. ``{"provider", "proxy"}``.
    """
    package_names = tuple(packages)
    retval = set()
    for config in apps.get_app_configs():
        if is_inside(config.name, package_names):
            retval.add(config.label)
    return retval


def documentation_strings(tree: ast.AST) -> set[int]:
    """
    Return the strings that document the code: docstrings, and the strings below a constant or an attribute.

    :param tree: The module's syntax tree.
    :returns: The ``id()`` of each string's node.
    """
    retval = set()
    for node in ast.walk(tree):
        # a string that is a statement of its own has no effect, and so can only be documentation.
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            retval.add(id(node.value))
    return retval


def get_model_label(node: ast.Call) -> str:
    """
    Return the model that a call of ``get_model("<app label>", "<Model>")`` names.

    :param node: A function call.
    :returns: The model's label, e.g. ``provider.Provider``, or an empty string for any other call.
    """
    function_name = ""
    if isinstance(node.func, ast.Attribute):
        function_name = node.func.attr
    if isinstance(node.func, ast.Name):
        function_name = node.func.id
    if function_name != "get_model" or len(node.args) < 2:
        return ""
    names = []
    for argument in node.args[:2]:
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            names.append(argument.value)
    if len(names) < 2:
        return ""
    return ".".join(names)


def named_in_strings(tree: ast.AST, packages: Iterable[str], labels: Iterable[str]) -> list[tuple[int, str]]:
    """
    Return the strings of a module that name a model or module of some apps.

    Documentation doesn't count.

    :param tree: The module's syntax tree.
    :param packages: The apps' packages, e.g. ``("smarter.apps.backoffice",)``.
    :param labels: The apps' labels, e.g. ``{"provider"}``.
    :returns: The line and text of each, e.g. ``(12, "provider.Provider")``.
    """
    package_names = tuple(packages)
    app_label_names = set(labels)
    documentation = documentation_strings(tree)
    retval: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        text = ""
        if isinstance(node, ast.Call):
            text = get_model_label(node)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in documentation:
            text = node.value
        if not text:
            continue
        line = getattr(node, "lineno", 0)
        if is_inside(text, package_names):
            retval.append((line, text))
            continue
        match = MODEL_LABEL_PATTERN.fullmatch(text)
        if match is not None and match.group(1) in app_label_names:
            retval.append((line, text))
    return retval
