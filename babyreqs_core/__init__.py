"""Dependency-light core for babyreqs (GUI-independent)."""

import warnings

from .common import (
    BASE_COLUMNS,
    DEFAULT_TITLE_METADATA,
    DEMO_SAMPLE_PARENT_LINKS,
    DEMO_SAMPLE_REQUIREMENTS,
    DEMO_SAMPLE_TITLE,
    KNOWN_META_KEYS,
    REQUIREMENT_FILE_PREFIX,
    REQUIREMENT_FILE_SUFFIX,
    REQUIREMENT_ID_PREFIX,
    STATUS_CHOICES,
    STATUS_COLOURS,
    VIRTUAL_COLUMNS,
    ColumnKind,
    ColumnSpec,
    CommitResult,
    RequirementLoadResult,
    Status,
    ValidationIssue,
    WritePlan,
    column_spec,
    column_specs,
    status_colour_spec,
    stringify,
)
from .documentation import DOCUMENTATION
from .errors import CommitError, BabyreqsError, RepositoryError, ValidationError
from .version import APP_NAME, DESCRIPTION, VERSION, __version__
from .git import GitClient
from .markdown import (
    Block,
    DEFAULT_CONTEXT,
    InlineToken,
    ListItem,
    RenderContext,
    configured_plantuml_command,
    markdown_cache_dir,
    markdown_to_plain,
    parse_inline,
    parse_markdown,
    plantuml_available,
    plantuml_status,
    render_math_image,
    render_markdown_html,
    render_plantuml_image,
    tokens_to_html,
    tokens_to_plain,
)
from .markdown_model import (
    CodeBlock,
    CodeToken,
    EmphasisToken,
    HeadingBlock,
    HorizontalRuleBlock,
    ImageToken,
    LinkToken,
    ListBlock,
    MathBlock,
    MathToken,
    ParagraphBlock,
    PlantUmlBlock,
    QuoteBlock,
    TableBlock,
    TextToken,
)
from .model import Requirement, RequirementSet, as_requirement
from .table_model import FilterAdjustment, RequirementTableModel, filters_hiding_row
from .pdf import (
    PDF_MARGIN,
    PDF_PAGE_HEIGHT,
    PDF_PAGE_WIDTH,
    StyledRun,
    build_requirements_pdf,
    load_png,
    load_title_metadata,
    merge_title_metadata,
    _PdfDocument,
    _load_title_metadata,
    _pdf_colour,
    _pdf_escape,
    _pdf_estimate_width,
    _pdf_safe_text,
    _pdf_wrap_text,
    _title_page_content,
)
from .repository import (
    RequirementWriteTransaction,
    RequirementsRepository,
    build_write_plan,
    commit_paths,
    commit_paths_from_staged,
    git_error,
    initialize_repository,
    is_git_repository,
    is_requirement_file,
    is_requirement_filename,
    load_requirement_rows,
    read_requirement_yaml,
    requirement_filename,
    requirements_diff,
    run_git,
    save_title_metadata,
    validate_rows,
    write_text_atomic,
)


# Older code used underscored aliases for the public functions above.  They
# keep working, but emit a DeprecationWarning so the migration is visible.
_DEPRECATED_ALIASES = {
    "_build_requirement_rows": "build_write_plan",
    "_build_requirements_pdf": "build_requirements_pdf",
    "_build_write_plan": "build_write_plan",
    "_commit_requirement_changes": "commit_paths",
    "_git_error": "git_error",
    "_initialize_repository": "initialize_repository",
    "_is_git_repository": "is_git_repository",
    "_is_requirement_file": "is_requirement_file",
    "_is_requirement_filename": "is_requirement_filename",
    "_load_requirement_rows": "load_requirement_rows",
    "_load_title_metadata": "load_title_metadata",
    "_markdown_cache_dir": "markdown_cache_dir",
    "_markdown_to_plain": "markdown_to_plain",
    "_parse_markdown": "parse_markdown",
    "_plantuml_available": "plantuml_available",
    "_plantuml_command": "configured_plantuml_command",
    "_read_requirement_yaml": "read_requirement_yaml",
    "_render_markdown_html": "render_markdown_html",
    "_render_math_image": "render_math_image",
    "_render_plantuml_image": "render_plantuml_image",
    "_requirement_filename": "requirement_filename",
    "_run_git": "run_git",
    "_save_title_metadata": "save_title_metadata",
    "_status_colour_spec": "status_colour_spec",
    "_stringify": "stringify",
    "_validate_rows": "validate_rows",
}


def __getattr__(name: str):
    target = _DEPRECATED_ALIASES.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    warnings.warn(
        f"babyreqs_core.{name} is deprecated; use babyreqs_core.{target} instead",
        DeprecationWarning,
        stacklevel=2,
    )
    return globals()[target]


__all__ = [name for name in globals() if not name.startswith("__")] + list(
    _DEPRECATED_ALIASES
) + ["__version__"]
