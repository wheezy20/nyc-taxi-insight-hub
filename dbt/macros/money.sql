{# Reusable macro 1: every monetary field is typed the same way (2dp numeric, null -> 0).
   TLC leaves some fee columns null; treating null as "no fee charged" is documented in the data dictionary. #}
{% macro money(col) -%}
    coalesce(round(({{ col }})::numeric, 2), 0)::numeric(12, 2)
{%- endmacro %}
