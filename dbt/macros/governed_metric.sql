{#
  Reusable macro 5: returns the governed SQL formula for a metric, read from the
  metric_catalogue seed at run time, so derived analytics models use the catalogue
  formula byte for byte (the same text Superset and the assistant use; Q6.4).
  Fails the run if the metric is not in the catalogue.
  At parse time (execute = false) it returns a placeholder so dbt can build the DAG.
#}
{% macro governed_metric(metric_name) -%}
  {#- calling ref() at parse time registers the dependency on the seed -#}
  {%- set catalogue = ref('metric_catalogue') -%}
  {%- if not execute -%}
    null
  {%- else -%}
    {%- set q -%}
      select formula_sql from {{ catalogue }} where metric_name = '{{ metric_name }}'
    {%- endset -%}
    {%- set res = run_query(q) -%}
    {%- if res.rows | length != 1 -%}
      {{ exceptions.raise_compiler_error("governed_metric: '" ~ metric_name ~ "' is not in metric_catalogue") }}
    {%- endif -%}
    ({{ res.rows[0][0] }})
  {%- endif -%}
{%- endmacro %}
