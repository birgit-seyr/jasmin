"""Guard: a migration leaves the release before it able to run.

The previous release runs against the new schema twice: while a deploy migrates
and its containers still serve, and after ``scripts/rollback.sh`` switches back
to it. Its code still reads and writes the columns and tables it knows, so a
migration that drops or renames one, or changes a column's type, breaks it:
``RemoveField``, ``RenameField``, ``DeleteModel``, ``RenameModel``,
``AlterModelTable``, and an ``AlterField`` whose column type changes. A longer
``max_length`` is exempt, as the earlier code reads and writes such a column
as before. Only the database side counts: removing a field from the state alone
(``SeparateDatabaseAndState``) keeps its column.

Raw SQL is held to the same, as a column already out of the state is dropped
that way: a ``RunSQL`` whose forward SQL drops, renames or retypes counts. SQL
that a ``RunPython`` function executes is not seen.

The safe way is expand and contract, over two releases: the first stops using
the column (a state-only removal, or a new column the code fills alongside the
old one), the next drops it. That second migration declares why it is safe at
module level, which this guard accepts::

    BREAKS_PREVIOUS_RELEASE = "0058 removed the field from the state a release ago"

Only migrations numbered above their app's ``CHECKED_AFTER`` entry are held to
this; the ones up to it came before the guard. An app without an entry is
checked in full.
"""

import re
import sys

from django.db import connection, migrations, models
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.state import ModelState, ProjectState

from apps.shared.tests.test_new_columns_have_database_defaults import (
    _database_operations,
    _project_app_labels,
)

# The highest migration number of each app when this guard came in.
CHECKED_AFTER = {
    "accounts": 8,
    "commissioning": 57,
    "cultivation": 7,
    "economics": 1,
    "gdpr": 5,
    "notifications": 3,
    "payments": 2,
    "staff": 7,
    "super_admin": 8,
    "support": 2,
    "tenants": 34,
}

DROPS_OR_RENAMES = (
    migrations.RemoveField,
    migrations.RenameField,
    migrations.DeleteModel,
    migrations.RenameModel,
    migrations.AlterModelTable,
)

BREAKING_SQL = re.compile(
    r"\bDROP\s+(?:COLUMN|TABLE)\b"
    r"|\bRENAME\b(?!\s+CONSTRAINT\b)"
    r"|\bALTER\s+COLUMN\s+\S+\s+(?:SET\s+DATA\s+)?TYPE\b",
    re.IGNORECASE,
)


def _forward_sql(operation) -> str:
    """The statements of a ``RunSQL``, given as one string or as a list of
    strings and ``(sql, params)`` pairs."""
    if isinstance(operation.sql, str):
        return operation.sql
    return ";\n".join(
        statement if isinstance(statement, str) else statement[0]
        for statement in operation.sql
    )


def _target(field) -> str:
    model = field.remote_field.model
    return (model if isinstance(model, str) else model._meta.label).lower()


def _changes_column_type(old, new) -> bool:
    if old.is_relation or new.is_relation:
        return type(old) is not type(new) or _target(old) != _target(new)
    if type(old) is type(new) and isinstance(new, models.CharField):
        return new.max_length is not None and (
            old.max_length is None or new.max_length < old.max_length
        )
    return old.db_type(connection) != new.db_type(connection)


def _breaking_operations(migration, state: ProjectState) -> list[str]:
    """``state`` is the project state before ``migration``; it is moved past it."""
    found = []
    for operation in migration.operations:
        for database_operation in _database_operations([operation]):
            if isinstance(database_operation, DROPS_OR_RENAMES):
                found.append(database_operation.describe())
            elif isinstance(database_operation, migrations.RunSQL):
                found.extend(
                    f"Raw SQL: {match.group()}"
                    for match in BREAKING_SQL.finditer(_forward_sql(database_operation))
                )
            elif isinstance(database_operation, migrations.AlterField):
                model = state.models.get(
                    (migration.app_label, database_operation.model_name_lower)
                )
                old = model.fields.get(database_operation.name) if model else None
                if old is not None and _changes_column_type(
                    old, database_operation.field
                ):
                    found.append(
                        f"{database_operation.describe()} (its column type changes)"
                    )
        operation.state_forwards(migration.app_label, state)
    return found


def _is_checked(app_label: str, name: str) -> bool:
    number = re.match(r"\d+", name)
    cutoff = CHECKED_AFTER.get(app_label)
    return cutoff is None or number is None or int(number.group()) > cutoff


def _declares_why_it_is_safe(migration) -> bool:
    module = sys.modules[type(migration).__module__]
    return bool(str(getattr(module, "BREAKS_PREVIOUS_RELEASE", "")).strip())


def test_migrations_keep_the_previous_release_running():
    project_apps = _project_app_labels()
    loader = MigrationLoader(None, ignore_no_migrations=True)
    offenders = [
        f"{app_label}.{name}: {operation}"
        for (app_label, name), migration in sorted(loader.disk_migrations.items())
        if app_label in project_apps
        and _is_checked(app_label, name)
        and not _declares_why_it_is_safe(migration)
        for operation in _breaking_operations(
            migration, loader.project_state((app_label, name), at_end=False)
        )
    ]
    assert not offenders, (
        "These migrations drop, rename or retype what the release before them "
        "still uses, which breaks it while the deploy migrates and after a "
        "rollback:\n  "
        + "\n  ".join(offenders)
        + "\nSplit the change over two releases: stop using the column or table "
        "in one (a state-only removal in SeparateDatabaseAndState, or a new "
        "column filled alongside the old one), and drop it in the next. That "
        "migration then says why it is safe at module level: "
        'BREAKS_PREVIOUS_RELEASE = "<the release that stopped using it>".'
    )


def test_every_cutoff_names_a_project_app():
    assert set(CHECKED_AFTER) <= _project_app_labels()


def test_detects_drops_renames_and_type_changes():
    state = ProjectState()
    state.add_model(
        ModelState(
            "example",
            "Thing",
            [
                ("id", models.CharField(primary_key=True, max_length=50)),
                ("name", models.CharField(max_length=100)),
                ("code", models.CharField(max_length=20)),
                ("amount", models.DecimalField(max_digits=10, decimal_places=2)),
                ("count", models.IntegerField()),
                ("note", models.TextField()),
                ("owner", models.ForeignKey("example.Owner", models.CASCADE)),
            ],
        )
    )
    state.add_model(
        ModelState(
            "example",
            "Owner",
            [("id", models.CharField(primary_key=True, max_length=50))],
        )
    )
    migration = migrations.Migration("0099_example", "example")
    migration.operations = [
        migrations.AlterField("thing", "name", models.CharField(max_length=200)),
        migrations.AlterField("thing", "code", models.CharField(max_length=10)),
        migrations.AlterField(
            "thing", "amount", models.DecimalField(max_digits=12, decimal_places=3)
        ),
        migrations.AlterField("thing", "count", models.IntegerField(null=True)),
        migrations.AlterField(
            "thing", "owner", models.ForeignKey("example.Owner", models.SET_NULL)
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[migrations.RemoveField("thing", "note")]
        ),
        migrations.RenameField("thing", "count", "total"),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RemoveField("thing", "note")]
        ),
        migrations.DeleteModel("Owner"),
        migrations.RunSQL("ALTER TABLE example_thing DROP COLUMN IF EXISTS note;"),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    [
                        "alter table example_thing rename column code to short_code",
                        (
                            "ALTER TABLE example_thing ALTER COLUMN name TYPE text",
                            None,
                        ),
                    ]
                )
            ]
        ),
        migrations.RunSQL("DROP TABLE example_owner;"),
        migrations.RunSQL(
            "ALTER TABLE example_thing ALTER COLUMN total SET DEFAULT 0;",
            reverse_sql="ALTER TABLE example_thing DROP COLUMN total;",
        ),
        migrations.RunSQL("ALTER TABLE example_thing ALTER COLUMN total DROP DEFAULT;"),
    ]
    assert _breaking_operations(migration, state) == [
        "Alter field code on thing (its column type changes)",
        "Alter field amount on thing (its column type changes)",
        "Rename field count on thing to total",
        "Remove field note from thing",
        "Delete model Owner",
        "Raw SQL: DROP COLUMN",
        "Raw SQL: rename",
        "Raw SQL: ALTER COLUMN name TYPE",
        "Raw SQL: DROP TABLE",
    ]
