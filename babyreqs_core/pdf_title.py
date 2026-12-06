"""Title-page metadata loading, flattening and merging."""

from __future__ import annotations

import copy
import os

import yaml

from .common import TITLE_FILE_NAMES
from .markdown import markdown_to_plain


_TITLE_KEYS = {"title", "document title", "project title", "name"}
_SUBTITLE_KEYS = {"subtitle", "sub title", "document subtitle"}
_CONTAINER_KEYS = {"fields", "details", "metadata"}


def _title_label(key: str) -> str:
    words = str(key).replace("_", " ").replace("-", " ").split()
    return " ".join(word[:1].upper() + word[1:] for word in words) or str(key)


def _format_title_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict):
        return "\n".join(
            f"{_title_label(key)}: {_format_title_value(child)}"
            for key, child in value.items()
            if _format_title_value(child)
        )
    if isinstance(value, (list, tuple, set)):
        return "\n".join(
            text for item in value if (text := _format_title_value(item))
        )
    return markdown_to_plain(str(value).strip())


def _flatten_title_metadata(data: object, prefix: str = "") -> list[tuple[str, object]]:
    items: list[tuple[str, object]] = []
    if not isinstance(data, dict):
        return [(prefix, data)] if prefix else []
    for key, value in data.items():
        label = str(key).strip()
        if not label:
            continue
        child_prefix = f"{prefix} {label}" if prefix else label
        if not prefix and label.lower() in _CONTAINER_KEYS:
            if isinstance(value, dict):
                items.extend(_flatten_title_metadata(value))
            elif isinstance(value, (list, tuple)):
                for entry in value:
                    if not isinstance(entry, dict):
                        items.append((label, entry))
                        continue
                    entry_label = entry.get("label") or entry.get("name") or entry.get("key")
                    if entry_label is not None and "value" in entry:
                        items.append((str(entry_label), entry["value"]))
                    else:
                        items.extend(_flatten_title_metadata(entry))
            else:
                items.append((label, value))
        elif isinstance(value, dict):
            items.extend(_flatten_title_metadata(value, child_prefix))
        else:
            items.append((child_prefix, value))
    return items


def _flatten_title_metadata_with_paths(
    data: object, prefix: str = "", path: tuple = ()
) -> list[tuple[str, object, tuple]]:
    """Like :func:`_flatten_title_metadata` but keep the source path."""

    items: list[tuple[str, object, tuple]] = []
    if not isinstance(data, dict):
        if prefix:
            items.append((prefix, data, path))
        return items
    for key, value in data.items():
        label = str(key).strip()
        if not label:
            continue
        child_prefix = f"{prefix} {label}" if prefix else label
        key_path = path + (key,)
        if not prefix and label.lower() in _CONTAINER_KEYS:
            if isinstance(value, dict):
                items.extend(_flatten_title_metadata_with_paths(value, "", key_path))
            elif isinstance(value, (list, tuple)):
                for index, entry in enumerate(value):
                    entry_path = key_path + (index,)
                    if not isinstance(entry, dict):
                        items.append((label, entry, entry_path))
                        continue
                    entry_label = entry.get("label") or entry.get("name") or entry.get("key")
                    if entry_label is not None and "value" in entry:
                        items.append((str(entry_label), entry["value"], entry_path + ("value",)))
                    else:
                        items.extend(_flatten_title_metadata_with_paths(entry, "", entry_path))
            else:
                items.append((label, value, key_path))
        elif isinstance(value, dict):
            items.extend(_flatten_title_metadata_with_paths(value, child_prefix, key_path))
        else:
            items.append((child_prefix, value, key_path))
    return items


def _set_title_path(metadata: dict, path: tuple, value: object) -> None:
    current: object = metadata
    for key in path[:-1]:
        current = current[key]  # type: ignore[index]
    current[path[-1]] = value  # type: ignore[index]


def _delete_title_path(metadata: dict, path: tuple) -> None:
    current: object = metadata
    for key in path[:-1]:
        current = current[key]  # type: ignore[index]
    last = path[-1]
    if isinstance(current, dict):
        current.pop(last, None)
    elif isinstance(current, list) and isinstance(last, int) and 0 <= last < len(current):
        # Mark list entries for pruning rather than removing them so later
        # indices in the same list stay valid.
        current[last] = None


def _prune_title_metadata(data: object) -> object:
    if isinstance(data, dict):
        cleaned: dict = {}
        for key, value in data.items():
            value = _prune_title_metadata(value)
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            cleaned[key] = value
        return cleaned
    if isinstance(data, list):
        cleaned_list: list = []
        for value in data:
            value = _prune_title_metadata(value)
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            cleaned_list.append(value)
        return cleaned_list
    return data


def _normalized_title_label(label: str) -> str:
    return " ".join(label.replace("_", " ").replace("-", " ").lower().split())


def merge_title_metadata(
    original: object,
    title: str,
    subtitle: str,
    fields: list[tuple[str, str]] | dict[str, str],
) -> dict:
    """Apply edited title-page values without flattening the original layout.

    Existing top-level keys and nested containers keep their shape; only the
    values the dialog exposes are changed, and removed fields are deleted from
    their original locations.
    """

    metadata: dict = copy.deepcopy(original) if isinstance(original, dict) else {}
    flattened = _flatten_title_metadata_with_paths(metadata)
    by_label: dict[str, tuple] = {}
    title_paths: set[tuple] = set()
    subtitle_paths: set[tuple] = set()
    for label, _value, path in flattened:
        by_label.setdefault(label, path)
        normalized = _normalized_title_label(label)
        if not title_paths and normalized in _TITLE_KEYS:
            title_paths.add(path)
        elif not subtitle_paths and normalized in _SUBTITLE_KEYS:
            subtitle_paths.add(path)

    field_items = fields.items() if isinstance(fields, dict) else fields
    desired = {label: value for label, value in field_items if label.strip()}

    special_paths = title_paths | subtitle_paths
    for label, path in by_label.items():
        if path in special_paths:
            continue
        if label not in desired:
            _delete_title_path(metadata, path)

    def assign(text: str, paths: set[tuple], default_key: str) -> None:
        text = (text or "").strip()
        if text:
            if paths:
                _set_title_path(metadata, next(iter(paths)), text)
            else:
                metadata[default_key] = text
        else:
            for path in paths:
                _delete_title_path(metadata, path)

    assign(title, title_paths, "title")
    assign(subtitle, subtitle_paths, "subtitle")

    def add_field(label: str, value: str) -> None:
        for key, container in metadata.items():
            if str(key).lower() in _CONTAINER_KEYS and isinstance(container, dict):
                container[label] = value
                return
        metadata[label] = value

    for label, value in desired.items():
        value = value.strip()
        if not value:
            continue
        path = by_label.get(label)
        if path is not None and path not in special_paths:
            try:
                _set_title_path(metadata, path, value)
                continue
            except (KeyError, IndexError, TypeError):
                pass
        add_field(label, value)

    return _prune_title_metadata(metadata)  # type: ignore[return-value]


def _title_page_content(metadata: object) -> tuple[str, str, list[tuple[str, str]]]:
    title = ""
    subtitle = ""
    fields: list[tuple[str, str]] = []
    for label, value in _flatten_title_metadata(metadata):
        text = _format_title_value(value)
        if not text:
            continue
        normalized = " ".join(label.replace("_", " ").replace("-", " ").lower().split())
        if not title and normalized in _TITLE_KEYS:
            title = text
        elif not subtitle and normalized in _SUBTITLE_KEYS:
            subtitle = text
        else:
            fields.append((label, text))
    return title, subtitle, fields


def load_title_metadata(repo_path: str) -> dict:
    """Read optional title-page fields from ``title.yaml`` in a repository."""

    if not os.path.isdir(repo_path):
        return {}
    for filename in sorted(os.listdir(repo_path)):
        if filename.lower() not in TITLE_FILE_NAMES:
            continue
        path = os.path.join(repo_path, filename)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                data = yaml.safe_load(handle)
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            fields: dict = {}
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                label = entry.get("label") or entry.get("name") or entry.get("key")
                if label is not None and "value" in entry:
                    fields[str(label)] = entry["value"]
                else:
                    fields.update(entry)
            return fields
        if data is not None:
            return {"title": data}
    return {}


_load_title_metadata = load_title_metadata

