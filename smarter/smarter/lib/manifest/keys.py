"""
Detect keys in a manifest that its Pydantic model doesn't define.

The manifest models ignore undefined keys, because the brokers also create them from dicts of Django objects, which have
additional fields. In a manifest that a client sends, an undefined key is an error, typically a misspelling, so the
brokers validate such manifests with :func:`unknown_keys`.
"""

import types
import typing
from typing import Any, Optional, Union

from pydantic import BaseModel

from smarter.lib.typing import SmarterDictType


def _models_of(annotation: Any) -> Optional[list[type[BaseModel]]]:
    """
    Return the Pydantic models in a type annotation, e.g. ``[Spec]`` for ``Optional[list[Spec]]``.

    :param annotation: The type annotation of a field.
    :returns: The models, or None if the annotation permits other values, such as a dict or string.
    """
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    origin = typing.get_origin(annotation)
    if origin in (Union, types.UnionType):
        models: list[type[BaseModel]] = []
        for arg in typing.get_args(annotation):
            if arg is type(None):
                continue
            arg_models = _models_of(arg)
            if arg_models is None:
                return None
            models.extend(arg_models)
        return models or None
    if origin in (list, tuple, set, frozenset):
        args = [arg for arg in typing.get_args(annotation) if arg is not Ellipsis]
        if len(args) == 1:
            return _models_of(args[0])
        return None
    if origin is typing.Annotated:
        annotated_type = typing.get_args(annotation)[0]
        return _models_of(annotated_type)
    return None


def _field_names(model: type[BaseModel]) -> SmarterDictType:
    """
    Return the keys that a model accepts, including aliases.

    :param model: The Pydantic model.
    :returns: The type annotation of each key.
    """
    retval: SmarterDictType = {}
    for name, field in model.model_fields.items():
        retval[name] = field.annotation
        for alias in (field.alias, field.validation_alias):
            if isinstance(alias, str):
                retval[alias] = field.annotation
    return retval


def unknown_keys(models: Union[type[BaseModel], list[type[BaseModel]]], data: Any, path: str = "") -> list[str]:
    """
    Return the keys in a manifest that its model doesn't define.

    Nested models are validated recursively, including those in lists. The keys of a value whose type isn't a model,
    e.g. the annotations, aren't validated.

    :param models: The Pydantic model of the data, or a list of alternative models.
    :param data: The manifest, or a part of it.
    :param path: The dotted path of ``data`` within the manifest.
    :returns: The dotted paths of the undefined keys, e.g. ``spec.config.temperatura``.
    """
    if isinstance(data, list):
        retval = []
        for index, item in enumerate(data):
            retval.extend(unknown_keys(models, item, f"{path}[{index}]"))
        return retval
    if not isinstance(data, dict):
        return []
    if not isinstance(models, list):
        models = [models]
    fields: SmarterDictType = {}
    for model in models:
        fields.update(_field_names(model))
    retval = []
    for key, value in data.items():
        if path:
            key_path = f"{path}.{key}"
        else:
            key_path = str(key)
        if key not in fields:
            retval.append(key_path)
            continue
        nested = _models_of(fields[key])
        if nested:
            retval.extend(unknown_keys(nested, value, key_path))
    return retval


__all__ = ["unknown_keys"]
