# Security and responsible reporting

Mojoski AI Benchmark is a learning and research tool that runs locally. It is not a production security sandbox or a guarantee that untrusted code is harmless.

The supported benchmark execution path confines candidate-generated code to restricted, disposable Docker environments rather than running it directly on your Windows host. The harness limits available tools and checks their effects. Those controls are defense in depth; they do not replace an up-to-date operating system, Docker installation or appropriate precautions around untrusted software.

Run the benchmark as a regular Windows user. Keep personal files and credentials out of exercise fixtures, and do not use sensitive real-world data as test inputs. Keep raw benchmark journals and local results private. An optional review ZIP contains report-relevant evidence and is screened for certain sensitive patterns, but that screening cannot guarantee that the contents are safe to disclose. Inspect an archive before sharing it.

## Reporting a potential vulnerability

Please do not post exploit details, credentials, private prompts, raw logs or unsanitized evidence in a public issue.

If private vulnerability reporting is available in this repository's GitHub Security tab, use it. Otherwise, open a brief issue asking the maintainer for a private reporting method, without revealing the vulnerability or attaching sensitive material. Once a private channel is agreed, useful details include:

- The affected project version or commit, operating system and relevant component versions.
- The expected security boundary and what actually happened.
- A minimal, non-sensitive way to reproduce the problem, preferably using a disposable test environment.
- Any known impact and proposed mitigation, if available.

Please allow reasonable time for review and remediation before publicly disclosing details. This is a volunteer project; there is no guaranteed response time. Security attention will focus on the current maintained release and main branch.
