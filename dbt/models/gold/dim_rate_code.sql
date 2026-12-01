{{ config(materialized='table') }}
select * from {{ ref('rate_codes') }}
