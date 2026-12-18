# Names vulture reports as unused that a framework or a signature needs.
# vulture reads this file as code that uses them; nothing imports it.
# Regenerate the candidates with `poetry run vulture --make-whitelist`, and keep
# only what a caller outside our code fixes.

# Parameters a framework passes by name or position.
sender  # signal receivers: apps/accounts/signals.py
auto_schema  # drf-spectacular extension hook: apps/authz/openapi.py
generator  # drf-spectacular postprocessing hooks: core/openapi.py
public  # drf-spectacular postprocessing hooks: core/openapi.py
app_configs  # Django system checks: apps/shared/host_capabilities.py
perm  # Django's has_perm(perm, obj): apps/shared/super_admin/models.py

# Keyword-only parameters of typing overloads: apps/cultivation/models/base.py
null

# A query parameter the summary endpoint accepts and passes on, which
# DocumentationSummaryService.get_summary does not read:
# apps/commissioning/services/documentation_summary_service.py
include_next_week
