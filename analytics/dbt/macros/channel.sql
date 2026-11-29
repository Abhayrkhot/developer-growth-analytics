{#
  Acquisition channel from first-touch fields. Order matters: explicit campaign tags win over
  the referrer, and a known referrer wins over "referral".
#}
{% macro channel(source, medium, campaign, referrer) -%}
  case
    when {{ medium }} = 'email' or {{ source }} = 'newsletter' then 'email'
    when {{ source }} in ('hn', 'hackernews') or {{ referrer }} = 'news.ycombinator.com' then 'hacker_news'
    when {{ source }} = 'reddit' or {{ referrer }} like '%reddit.com' then 'reddit'
    when {{ source }} in ('x', 'twitter') or {{ referrer }} in ('x.com', 't.co', 'twitter.com') then 'x'
    when {{ source }} = 'linkedin' or {{ referrer }} like '%linkedin.com' or {{ referrer }} = 'lnkd.in' then 'linkedin'
    when {{ referrer }} ~ '(^|\.)(google|bing|duckduckgo|yahoo|ecosia|kagi|baidu|yandex)\.' then 'search'
    when {{ referrer }} = 'github.com' then 'github'
    when {{ campaign }} is not null or {{ source }} is not null then 'campaign'
    when {{ referrer }} is not null then 'referral'
    else 'direct'
  end
{%- endmacro %}
