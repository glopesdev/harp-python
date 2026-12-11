"""Emit a Python module of register classes from a device schema.

A generated device package is already a module, with register classes at module level
and a ``REGISTER_MAP`` beside them, as the ``harp-device`` README describes.
:func:`create_device_module` builds the same structure at runtime from a ``device.yml``,
so a device built from a schema and a generated one are accessed the same way, by name
from the module or by address through ``REGISTER_MAP``.
"""

import codecs
import types
from typing import Any, Mapping, Optional, Protocol, runtime_checkable

from harp.protocol import RegisterBase

from harp.device.core import REGISTER_MAP as CORE_REGISTER_MAP
from ._emit import ConverterValue, _Emitter, parse_device_schema

_DEFAULT_NAME = "Device"
"""Module name used when the schema carries no ``device`` header."""


@runtime_checkable
class DeviceModuleLike(Protocol):
    """Any module that describes a device, however it was produced.

    A generated device package is a plain module, so no class stands for it. What
    identifies it is that it describes a device. Structural matching therefore accepts
    both it and :class:`DeviceModule`, and rejects the core register set, which carries
    registers but is not a device.

    ``DEVICE_NAME`` and ``DEVICE_METADATA`` are both required, so a recording always
    carries its name and its schema. A schema with no ``device`` header still builds,
    since :class:`DeviceModule` declares ``DEVICE_NAME`` and leaves it empty.
    """

    DEVICE_NAME: str
    WHO_AM_I: int
    DEVICE_METADATA: str
    REGISTER_MAP: dict[int, type[RegisterBase[Any]]]


class DeviceModule(types.ModuleType):
    """The type of the module returned by :func:`create_device_module`.

    The declarations of the schema are accessed by name and typed ``Any``, since they
    exist only at runtime. ``DEVICE_NAME``, ``DEVICE_METADATA``, ``REGISTER_MAP``,
    ``WHO_AM_I``, and ``__all__`` are declared here and carry their own types.
    """

    DEVICE_NAME: str
    """The device name declared by the schema. Empty when absent."""

    WHO_AM_I: int
    """The device identity declared by the schema. ``0`` when absent."""

    DEVICE_METADATA: str
    """The schema text, with line endings normalized to ``\\n``."""

    REGISTER_MAP: dict[int, type[RegisterBase[Any]]]
    """Address -> register class, the core Harp registers merged with those of the schema."""

    __all__: list[str]
    """The declarations of the schema, beside ``DEVICE_NAME``, ``DEVICE_METADATA``,
    ``REGISTER_MAP``, and ``WHO_AM_I``."""


def create_device_module(
    text: str | bytes,
    *,
    name: Optional[str] = None,
    converters: Optional[Mapping[str, ConverterValue]] = None,
    require_converters: bool = True,
) -> DeviceModule:
    """Emit a module of register classes from ``device.yml`` text.

    The module contains what the schema declares, its registers beside the enums and
    payload classes they are built from, so ``behavior.AnalogData``,
    ``behavior.AnalogDataPayload``, and ``behavior.EncoderModeMask`` all resolve while a
    core register such as ``WhoAmI`` is imported from :mod:`harp.device.core`, which
    keeps one definition of each. This is the same set held by a generated device
    package. A name that describes two declarations is rejected rather than shadowed.
    Beside them it carries:

    * ``REGISTER_MAP``, the device address space, so the core registers are
      present here even though the module does not declare them;
    * ``WHO_AM_I``, the identity declared by the schema, which is ``0`` for an
      unregistered device;
    * ``DEVICE_METADATA``, the schema text with line endings normalized to ``\\n``, in
      the form declared by a generated package;
    * ``DEVICE_NAME``, the ``device`` name of the schema, or ``name`` when specified,
      and empty for a header-less register fragment. Recordings are written under this
      name, so :class:`~harp.data.DatasetReader` matches files by it;
    * ``__name__``, the same name, which falls back to ``"Device"`` so the module is
      never anonymous. It identifies the module rather than the device, and is not part
      of what a device module promises;
    * ``__doc__``, the optional ``description`` of the schema.

    Because the names come from the schema at runtime they don't autocomplete, and
    each resolves as ``Any`` rather than its own type. A generated device package is
    a real module on disk and gives both. On an address clash the device register
    replaces the core one in ``REGISTER_MAP``.

    ``text`` is the schema itself rather than a path to it, which matches
    :func:`parse_device_schema`, so read the file first. The module is **not**
    registered in :data:`sys.modules`, so it cannot be imported and two
    schemas may share a name without clashing. Bind the result::

        behavior = create_device_module(Path("device.yml").read_bytes())
        behavior.AnalogData
    """
    schema_text = _metadata_text(text)
    device = parse_device_schema(schema_text)
    emitter = _Emitter(device, converters, require_converters)
    registers = emitter.emit()
    device_name = name or device.device or ""
    module_name = device_name or _DEFAULT_NAME

    contents: dict[str, Any] = {**emitter.enums, **emitter.payloads, **registers}
    register_map = {cls.address: cls for cls in CORE_REGISTER_MAP.values()}
    register_map.update({cls.address: cls for cls in registers.values()})

    for declaration in contents.values():
        declaration.__module__ = module_name

    module = DeviceModule(module_name, device.description)
    vars(module).update(
        contents,
        DEVICE_NAME=device_name,
        DEVICE_METADATA=schema_text,
        REGISTER_MAP=register_map,
        WHO_AM_I=int(device.whoAmI or 0),
        __all__=[*sorted(contents), "DEVICE_NAME", "DEVICE_METADATA", "REGISTER_MAP", "WHO_AM_I"],
    )
    return module


def _metadata_text(text: str | bytes) -> str:
    """The schema as a string, in the form declared by a generated package.

    Python reads every line ending in a source file as ``\\n``, so a generated package
    always holds ``\\n``. This normalization makes both paths agree for the same file.
    A byte string is decoded by its byte order mark where it carries one, and as UTF-8
    otherwise, which is how ``pydantic-yaml`` reads the same bytes. The schema is then
    parsed from the decoded string, so the parsed model and the stored text agree.
    """
    if isinstance(text, bytes):
        bom_utf16 = text.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        text = text.decode("utf-16" if bom_utf16 else "utf-8-sig")
    return text.replace("\r\n", "\n").replace("\r", "\n")
