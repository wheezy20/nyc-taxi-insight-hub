{# Reusable macro 3: division that returns null instead of failing on zero denominators. #}
{% macro safe_divide(numerator, denominator) -%}
    ({{ numerator }})::numeric / nullif(({{ denominator }})::numeric, 0)
{%- endmacro %}
