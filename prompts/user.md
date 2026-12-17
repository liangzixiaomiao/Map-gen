请为下面的学习目标生成一条完整的 JSON 学习路线数据：

- 学习主题：{{ topic }}
- 目标人群：{{ audience }}
- 可投入时间：{{ duration }}
{% if notes %}- 额外要求：{{ notes }}
{% endif %}

## 必须遵守的 JSON Schema

```json
{{ schema }}
```
