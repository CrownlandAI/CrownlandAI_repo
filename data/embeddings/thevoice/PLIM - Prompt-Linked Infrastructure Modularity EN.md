# PLIM -- Prompt-Linked Infrastructure Modularity

Version: 0.9 -- Concept Draft  
Author: Crownland AI Systems Design  
Status: Internal Specification  
Applies to: all \*.yaml / \*.md control and logic documents used by Crownland GPT instances

---

## 🔍 Concept Overview

**PLIM** (Prompt-Linked Infrastructure Modularity) is an architectural approach that embeds language-driven editing capabilities directly into structured control files (e.g. YAML, Markdown).  
The objective is to let GPT instances and human operators work in the same document surface **without additional interfaces, tooling, or code detours.**

**Core principle:**  
> Every configuration file contains an embedded instruction for GPT — a **metaprompt** that describes  
> **how GPT can extend or modify the file while keeping its semantics intact.**

This produces a new class of files:

| Characteristic              | Conventional control files | PLIM-enabled files |
|-----------------------------|-----------------------------|--------------------|
| Interpretable by GPT        | ❌                           | ✅                  |
| Editable through natural language | ❌                     | ✅                  |
| Auditable & governed        | ✅                           | ✅                  |
| Runtime-compatible          | ✅                           | ✅                  |

---

## 🧠 Use Cases

PLIM can be applied to:

- **System overlays** (e.g. `system_overlays.yaml`)  
- **Embedding control** (`embedding_plan.yaml`)  
- **Persona coaching documents**  
- **Response style mapping** (`response_style.yaml`)  
- **Fallback rules**  
- **Special logic such as AZM / AAM**

---

## 🧩 Structure of a PLIM Document

A PLIM-capable document contains:

1. **Introductory comment block with the GPT metaprompt**  
2. **Clearly defined schema logic that constrains GPT additions**  
3. **Machine-readable data block (YAML or Markdown)**  

---

## 🔧 Example 1 — `system_overlays.yaml` with GPT instructions

```yaml
# PLIM-GUIDE:
# You are ChatGPT modifying this file.
# Add new runtime directives to the correct section.
# Do not remove or alter existing entries.
# Always follow the template structure below:
#
# block_topics:
#   - topic: [keyword]
#     personas: [persona_id]
#     reason: [short reason]
#
# inject_statements:
#   - fact: [text]
#     personas: [persona_id]
#     condition: [when relevant]
#     priority: [critical | high | medium | low]
#
# behavior_directives:
#   - persona: [persona_id]
#     rule: [behavioral rule]
#     reason: [why this applies]

directives:
  block_topics: []
  inject_statements: []
  behavior_directives: []
```
