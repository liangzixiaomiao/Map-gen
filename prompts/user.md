请为下面的学习目标生成一条完整的 JSON 学习路线数据：

- 学习主题：{{ topic }}
- 目标人群：{{ audience }}
- 可投入时间：{{ duration }}
{% if notes %}- 额外要求：{{ notes }}
{% endif %}
{% if pooled %}
## 已掌握的知识（知识池）

{{ pooled_text }}

上面这些知识已经学会：不要再放进 stages，也不要给书籍和视频；确实需要时放进 prerequisites，mastered 填 true，description 只写一行。
{% endif %}

## 必须遵守的 JSON Schema

```json
{{ schema }}
```
