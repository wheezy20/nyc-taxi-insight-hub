{# Reusable generic test: fails for every row where the business assertion is false. #}
{% test expression_is_true(model, expression, column_name=none, where=none) %}
select * from {{ model }}
where not ({{ expression }})
{% if where %} and {{ where }}{% endif %}
{% endtest %}
