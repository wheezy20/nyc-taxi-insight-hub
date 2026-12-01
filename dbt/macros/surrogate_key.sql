{# Reusable macro 2: deterministic surrogate key (md5 of the business/technical key).
   Same input -> same key on every rebuild, so keys are stable across full refreshes. #}
{% macro surrogate_key(cols) -%}
    md5({% for c in cols %}coalesce(cast({{ c }} as text), '~'){% if not loop.last %} || '|' || {% endif %}{% endfor %})
{%- endmacro %}
