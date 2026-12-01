{{ config(materialized='table') }}
select * from {{ ref('vendors') }}
