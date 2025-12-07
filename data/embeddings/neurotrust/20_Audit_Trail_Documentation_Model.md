& ChatGPT
Audit
Trail Documentation
Documentation Model
Model for
for GPT-Based
GPT-Based
Audit Trail

PSD
PSD Eligibility
Eligibility Systems
Systems
This
This structured
structured audit
audit trail
trail model
model is
is designed
designed to
to ensure
ensure transparency,
transparency, traceability,
traceability, and
and legal
legal
accountability in
in GPT-driven
GPT-driven evaluations
evaluations of
of eligibility
eligibility for
for Psychiatric
Psychiatric Service
Service Dogs
Dogs (PSDs).
(PSDs). It
It addresses
addresses
accountability
requirements across
across U.S.
U.S. laws
laws (ADA,
(ADA, ACAA),
ACAA), EU
EU frameworks
frameworks (EAA
(EAA and
and national
national laws),
laws), and
and international
international
requirements
standards
standards (UN
(UN CRPD).
CRPD). The
The model
model is
is divided
divided into
into four
four modules,
modules, each
each capturing
capturing specific
specific information
information with
with
clearly
AI integration
clearly labeled
labeled fields.
fields. The
The audit
audit trail
trail is
is suitable
suitable for
for real-time
real-time AI
integration and
and post-hoc
post-hoc reviews,
reviews,
enabling both
both immediate
immediate transparency
transparency and
and later
later audits
audits (e.g.
(e.g. for
for certification
certification defense
defense or
or compliance
compliance checks).
checks).
enabling
All
data is
is logged
logged in
in a
a privacy-conscious
privacy-conscious manner
manner and
and aligned
aligned with
with ethical
ethical and
and legal
legal standards.
standards.
All data

Input
Input Capture
Capture Module
Module
This module
module logs
logs the
the user’s
user's input
input and
and context.
context. It
It captures
captures what
what the
the user
user communicates
communicates and
and relevant
relevant
This
metadata, establishing
establishing a
a foundation
foundation for
for traceability.
traceability. Key
Key fields
fields include:
include:
metadata,
timestamp –- ISO
ISO 8601
8601 date-time
date-time when
when input
input was
received (for
(for sequence
sequence tracking
tracking and
and
•« timestamp
was received
accountability).
accountability).

•* modality
modality –- Input
Input mode
mode (e.g.
(e.g.| "text"
"text" ,, "voice"
"voice" ,| etc.),
etc.), indicating
indicating how
how the
the user
user provided
provided
information.
information.
•« interaction_type
interaction_type –- The
The context
context of
of the
the interaction
interaction (e.g.
(e.g. "initial_intake"
"initial_intake" ,, "follow_up"
"follow_up" ,,
"clarification_query"
"clarification_query™" ).
).
•« user_token_hashed
without exposing
user_token_hashed –- An
An optional
optional hashed
hashed user
user identifier
identifier for
for linking
linking sessions
sessions without
exposing
personal identity
identity (ensures
(ensures pseudonymous
pseudonymous tracking
tracking consistent
consistent with
with privacy
privacy laws).
laws).
personal
input_content –- The
The user’s
user’s raw
raw input
input content
content (text
(text transcription
transcription of
of what
what the
the user
user said
said or
or wrote),
•« input_content
wrote),
preserved
preserved verbatim
verbatim for
for accuracy.
accuracy.
•+ session_id
A session
session_id –- A
session or
or conversation
conversation ID
ID to
to tie
tie together
together related
related interactions
interactions in
in a
a multi-step
multi-step
evaluation.
evaluation.
Example
Example Entry:
Entry:

{
"timestamp":
"timestamp": "2025-06-01T12:34:56Z",
"2025-06-01T12:34:56Z",
"modality": "text",
"text",
"modality":
"interaction_type": "initial_intake",
"initial_intake",
"interaction_type":
"user_token_hashed":
"user_token_hashed": "a9f5c8...d1e0",
"a9f5c8...d1e0",
"input_content":
"input_content":
"I have
have severe
severe panic
panic attacks
attacks in
in public
public places
places and
and wonder
wonder if
if a
a psychiatric
psychiatric
"I
service dog
dog could
could help
help me."
me."
service
}}

1

In
In this
this example,
example, the
the system
system logs
logs aa text-based
text-based initial
initial intake
intake at
at the
the given
given timestamp.
timestamp. The
The user’s
user’'s statement
statement
about
about “panic
“panic attacks
attacks in
in public
public places”
places” is
is recorded
recorded exactly.
exactly. A
A hashed
hashed token
token identifies
identifies the
the session
session in
in a
a privacyprivacyrespecting way
way (pseudonymized
(pseudonymized so
so no
no direct
direct personal
personal identifier
identifier is
is stored).
stored). Capturing
Capturing the
the modality
modality and
and
respecting
interaction type
type clarifies
clarifies that
that this
this was
was an
an initial
initial text
text intake.
intake. This
This detailed
detailed input
input log
log ensures
ensures transparency,
transparency,
interaction
allowing
what information
AI received
when. It
with health
allowing auditors
auditors to
to later
later see
see exactly
exactly what
information the
the Al
received and
and when.
It also
also aligns
aligns with
health
data
data audit
audit standards
standards requiring
requiring precise
precise record-keeping
record-keeping and
and privacy
privacy protection
protection 11 ..

Interpretive Processing
Processing Module
Module
Interpretive
After capturing
After
capturing input,
input, the
the system
system interprets
interprets the
the user’s
user's statements
statements by
by linking
linking them
them to
to clinical
clinical and
and legal
legal
reference
reference frameworks.
frameworks. This
This module
module creates
creates a
a mapping
mapping of
of the
the user’s
user's described
described symptoms/needs
symptoms/needs to
to
standardized codes
codes and
and legal
legal concepts.
concepts. Key
Key fields
fields and
and logic
logic include:
include:
standardized
•« extracted_conditions
extracted_conditions –- Mappings
Mappings of
of user
user input
input to
to clinical
clinical codes,
codes, such
such as:
as:
DSM-5 diagnosis
diagnosis codes
codes or
or labels
labels (e.g.,
(e.g., Panic
Panic Disorder
Disorder ).
).
•* DSM-5
ICD-11 codes
codes for
for medical
medical classification
classification (e.g.,
(e.g., |MB24
MB24 | for
for panic
panic disorder).
disorder).
•+ ICD-11
ICF codes
codes for
for functional
functional impairment
impairment (e.g.,
(e.g., d240
d240 for
for “handling
“handling stress
stress and
and other
other psychological
psychological
•« ICF
demands”).
demands”).
legal_anchors –- Jurisdiction-specific
legal references
references annotated
annotated in
in neutral
neutral language,
language, for
for example:
example:
•+ legal_anchors
Jurisdiction-specific legal
•« ADA
ADA –- Relevant
ADA category,
substantially limiting
Relevant ADA
category, e.g.
e.g. “mental
“mental impairment
impairment substantially
limiting a
a major
major life
life activity”
activity” 2 ..
•« ACAA
ACAA –- Air
Air travel
psychiatric disability
travel context,
context, e.g.
e.qg. “qualified
“qualified individual
individual with
with psychiatric
disability requiring
requiring service
service
animal” 3 ..
animal”
EAA/CRPD –- EU
EU and
and international
international context,
context, e.g.
e.g. “long-term
“long-term mental
mental impairment
impairment impacting
impacting full
•« EAA/CRPD
full

participation (CRPD
Article 1)”
participation
(CRPD Article
1)" 4 ..
•« trace_explanation
A step-by-step
AI interpreted
trace_explanation –- A
step-by-step natural
natural language
language trace
trace of
of how
how the
the Al
interpreted the
the input.
input. This
This
includes how
how specific
specific terms
terms were
understood. For
For example,
example, it
it might
might note
note that
that “the
“the phrase
panic
includes
were understood.
phrase ‘panic
attacks in
in public’
was mapped
mapped to
to DSM-5
DSM-5 Panic
Panic Disorder
Disorder criteria
criteria and
and ICF
code d240
d240 (difficulty
(difficulty handling
handling
attacks
public’ was
ICF code
stress
public settings),
settings), indicating
functional limitation
The trace
stress in
in public
indicating a
a significant
significant functional
limitation in
in community
community activities.”
activities.” The
trace
uses
uses neutral
neutral phrasing
phrasing and
and cites
cites legal
legal concepts
concepts without
without bias,
bias, ensuring
ensuring the
the interpretation
interpretation is
is
transparent and
and reviewable.
reviewable.
transparent
Example
Example Entry:
Entry:

{
"extracted_conditions":
"extracted_conditions": {{
"DSM-5": ["Panic
["Panic Disorder"],
Disorder"],
"DSM-5":
"ICD-11": ["MB24"],
["MB24"],
"ICD-11":
"ICF":
"ICF": ["d240",
["d240", "d760"]
"d760"]
},
b
"legal_anchors": {{
"legal_anchors":
"ADA": "Mental
"Mental impairment
impairment limiting
limiting major
major life
life activities
activities (ADA
(ADA Title
Title II)",
II)",
"ADA":
"ACAA":
"ACAA": "Psychiatric
"Psychiatric disability
disability qualifying
qualifying for
for service
service animal
animal (14
(14 CFR
CFR 382)",
382)",
"EAA/CRPD":
"EAA/CRPD": "Long-term
"Long-term mental
mental impairment
impairment affecting
affecting participation
participation (CRPD
(CRPD Art
Art
H"
1)"
},
b
"trace_explanation":
"trace_explanation":

2

"User
"User reported
reported 'panic
'panic attacks
attacks in
in public'.
public'. Mapped
Mapped to
to DSM-5
DSM-5 Panic
Panic Disorder
Disorder and
and
ICD-11 code
code MB24.
MB24. Linked
Linked to
to ICF
ICF code
code d240
d240 (difficulty
(difficulty handling
handling stress)
stress) showing
showing
ICD-11
functional impact
impact on
on public
public life.
life. Classified
Classified under
under ADA
ADA as
as a
a psychiatric
psychiatric
functional
impairment
impairment substantially
substantially limiting
limiting a
a major
major life
life activity
activity (e.g.,
(e.g., going
going out
out in
in
public)
public) and
and under
under CRPD/EAA
CRPD/EAA as
as a
a disability
disability impacting
impacting equal
equal participation."
participation."”
}}
Here, the
the extracted_conditions
extracted_conditions field
field shows
shows the
the AI
identified a
a likely
likely condition
condition (Panic
(Panic Disorder)
Disorder) and
and
Here,
AI identified
associated
with standard
associated it
it with
standard codes
codes (DSM-5
(DSM-5 and
and ICD-11).
ICD-11). It
It also
also identified
identified ICF
ICF functional
functional codes:
codes: for
for instance,
instance,
d240
d240 | corresponds
corresponds to
to handling
handling stress,
stress, reflecting
reflecting how
how panic
panic attacks
attacks impair
impair the
the user’s
user's functioning.
functioning. The
The

legal_anchors
ADA, a
legal_anchors then
then contextualize
contextualize this
this in
in terms
terms of
of disability
disability rights
rights law:
law: under
under ADA,
a panic
panic disorder
disorder causing
causing
an inability
inability to
to function
function in
in public
public constitutes
constitutes a
a protected
protected disability
disability (a
(a mental
mental impairment
impairment that
that “substantially
“substantially
an
limits one
one or
or more
more major
major life
life activities”
activities” 2 ).
). Under
Under the
the ACAA’s
ACAA’ rules
rules for
for air
air travel,
travel, this
this would
qualify as
as a
a
limits
would qualify
psychiatric
psychiatric service
service animal
animal situation
situation (since
(since the
the law
law defines
defines a
a service
service animal
animal as
as a
a dog
dog trained
trained to
to assist
assist
3
individuals
).
with
individuals with
with psychiatric
psychiatric or
or other
other disabilities
disabilities
). Under
Under European/international
European/international standards,
standards, it
it aligns
aligns with
the CRPD
CRPD principle
principle that
that persons
persons with
mental impairments
impairments have
have the
the “right
“right to
to animal
animal assistance”
assistance”
and must
must be
be
the
with mental
and
able to
to participate
participate equally
equally 4 .. The
The trace_explanation
trace_explanation is
is written
written in
in plain
plain language,
language, showing
showing exactly
exactly how
how the
the
able
user’s
words were
user’s words
were translated
translated into
into clinical
clinical and
and legal
legal terms.
terms. This
This ensures
ensures traceability:
traceability: anyone
anyone reviewing
reviewing the
the
log
AI’s reasoning
log can
can follow
follow the
the Al's
reasoning path
path from
from user
user input
input to
to interpretation,
interpretation, which
which is
is crucial
crucial for
for accountability
accountability
and for
for explaining
explaining the
the AI’s
AI's decision
decision basis.
basis.
and

Conclusion
Conclusion Generation
Generation Module
Module
In
AI uses
In this
this module,
module, the
the AI
uses the
the interpreted
interpreted data
data to
to arrive
arrive at
at an
an eligibility
eligibility evaluation
evaluation or
or recommendation,
recommendation,
such as
as whether
the user
user likely
likely qualifies
qualifies for
for a
a PSD.
PSD. The
The process
process is
is recorded
recorded step-by-step,
step-by-step, documenting
documenting the
the
such
whether the
logic, thresholds,
thresholds, and
and outcomes.
outcomes. Key
Key elements
elements include:
include:
logic,

evaluation_steps –- An
An ordered
ordered list
list of
of logical
logical steps
steps or
or checks
checks the
the system
system performed,
performed, each
each with
an
•+ evaluation_steps
with an
outcome. For
For example:
example:
outcome.

•« Condition
Verify if
Condition Check:
Check: Verify
if aa diagnosable
diagnosable psychiatric
psychiatric condition
condition is
is present
present (e.g.,
(e.g., Panic
Panic Disorder
Disorder
identified)
identified) –- Result:
Result: yes.
yes.
Check: Determine
Determine if
if the
the condition
condition causes
causes substantial
substantial functional
functional impairment
impairment (using
(using ICF
ICF
•« Impairment
Impairment Check:
mapping or
or user’s
user’s description)
description) –- Result:
Result: yes,
yes, e.g.
e.g. unable
unable to
to navigate
navigate public
public spaces
spaces without
support.
mapping
without support.
•* Mitigation
Mitigation Check:
Check: Confirm
Confirm that
that a
a PSD
PSD could
could provide
provide effective
effective assistance
assistance (e.g.,
(e.g., dog
dog can
can be
be trained
trained to
to
anticipate
yes (task
anticipate panic
panic attacks
attacks and
and guide
guide user
user to
to safety)
safety) –- Result:
Result: yes
(task identified
identified matches
matches user’s
user’s
needs).
needs).
Exclusion Check:
Check: Rule
Rule out
out alternative
alternative explanations
explanations or
or simpler
simpler accommodations
accommodations (ensure
(ensure the
the need
need for
for a
a
•* Exclusion
PSD
justified) –- Result:
PSD is
is justified)
Result: no
no alternatives
alternatives found
found that
that meet
meet this
this need.
need.
•+ thresholds_met
whether key
were met
thresholds_met –- A
A summary
summary of
of whether
key criteria
criteria for
for PSD
PSD recommendation
recommendation were
met (e.g.,
(e.qg.,
"diagnosis_confirmed": true
true ,, "functional_impairment_substantiated":
"functional_impairment_substantiated": true
true ,|,
"diagnosis_confirmed":
"task_feasible": true
true).
"task_feasible":
).
conclusion –- The
The AI’s
AI's resulting
resulting conclusion
conclusion or
or recommendation.
recommendation. For
For instance:
instance: "Eligible
"Eligible for
for
•+ conclusion
psychiatric service
service dog
dog recommendation"
recommendation" or
or|"Additional
evaluation needed"
needed" (if
(if
psychiatric
"Additional evaluation
some criteria
criteria were
not satisfied).
satisfied).
some
were not
confidence_score –- (Optional)
(Optional) A
confidence level
level or
or probability
probability the
the AI
assigns to
to its
its conclusion
conclusion (e.g.,
(e.g.,
•+ confidence_score
A confidence
AI assigns
0.92
0.92 for
for 92%
92% confident),
confident), supporting
supporting transparency
transparency about
about uncertainty.
uncertainty.

3

•* generated_at
version info
generated_at –- Timestamp
Timestamp of
of when
when this
this conclusion
conclusion was
was generated
generated (with
(with version
info for
for the
the
algorithm
algorithm if
if applicable).
applicable).
logic_version –- Version
identifier of
of the
the decision
decision logic
logic or
or AI
Al model
model used
used (to
(to trace
trace which
ruleset or
or
•+ logic_version
Version identifier
which ruleset
model parameters
parameters were
in effect,
effect, useful
useful for
for audits
audits if
if the
the logic
logic evolves
evolves over
over time).
time).
model
were in
Example Entry:
Entry:
Example

{{
"evaluation_steps": [[
"evaluation_steps":
"step": "Diagnosis
"Diagnosis Identified",
Identified", "description":
"description": "Detected
"Detected DSM-5
DSM-5 Panic
Panic
{{ "step":

Disorder
Disorder from
from user
user input",
input", "result":
"result": true
true },
},
{{ "step":
"step": "Functional
"Functional Impairment",
Impairment", "description":
"description": "User's
"User's panic
panic attacks
attacks
substantially limit
limit major
major life
life activities
activities (cannot
(cannot be
be in
in public
public alone)",
alone)",
substantially
"result": true
true },
},
"result":
{{ "step":
"step": "Task
"Task Feasibility",
Feasibility", "description":
"description": "A
"A trained
trained service
service dog
dog can
can
perform
perform tasks
tasks to
to mitigate
mitigate panic
panic attacks
attacks (e.g.,
(e.g., alert
alert &
& guide
guide to
to safe
safe space)",
space)",
"result": true
true },
},
"result":
"step": "No
"No Alternative
Alternative Adequate",
Adequate", "description":
"description":
{{ "step":

"No
"No simpler
simpler intervention
intervention provides
provides equivalent
equivalent benefit
benefit (user
(user still
still impaired
impaired
despite
despite therapy/medication)",
therapy/medication)", "result":
"result": true
true }
}
],
1,
"thresholds_met": ["diagnosis_confirmed",
["diagnosis_confirmed", "impairment_substantiated",
"impairment_substantiated",
"thresholds_met":
"task_applicable"],
"task_applicable"],
"conclusion":
"conclusion": "Eligible
"Eligible for
for PSD
PSD (provisional
(provisional recommendation)",
recommendation)",
"confidence_score": 0.94,
0.94,
"confidence_score":
"generated_at": "2025-06-01T12:35:10Z",
"2025-06-01T12:35:10Z",
"generated_at":
"logic_version":
"logic_version": "PSD_Assess_v1.0"
"PSD_Assess_v1.0"
}
In
In this
this example,
example, the
the system’s
system’s reasoning
reasoning is
is broken
broken down
down into
into transparent
transparent steps.
steps. It
It confirms
confirms a
a qualifying
qualifying
condition (Panic
(Panic Disorder)
Disorder) and
and that
that the
the user’s
user’s ability
ability to
to function
function is
is substantially
limited by
by this
this condition
condition –condition
substantially limited
satisfying the
the ADA’s
ADAs definition
definition of
of disability
disability (mental
(mental impairment
impairment limiting
limiting major
major life
life activities)
activities) 55 .. It
It then
then
satisfying
notes
notes that
that a
a service
service dog
dog could
could perform
perform specific
specific tasks
tasks (like
(like sensing
sensing oncoming
oncoming anxiety
anxiety attacks
attacks and
and responding
responding
appropriately)
which meets
work be
appropriately) to
to help
help the
the user,
user, which
meets the
the requirement
requirement that
that the
the dog’s
dog's work
be directly
directly related
related to
to the
the
6
disability ¢ .. All
All key
key threshold
threshold criteria
criteria are
are met:
met: the
the presence
presence of
of a
a disability,
disability, evidence
evidence of
of functional
functional
disability
impairment, and
and a
a matching
matching mitigating
mitigating task.
task. The
The conclusion
conclusion is
is that
that the
the user
user is
is likely
likely eligible
eligible for
for a
a PSD
PSD
impairment,
recommendation.
A confidence
would
recommendation. A
confidence score
score is
is provided
provided to
to indicate
indicate high
high certainty,
certainty, but
but any
any lower
lower confidence
confidence would
signal
version ensure
signal the
the need
need for
for further
further human
human evaluation.
evaluation. The
The timestamp
timestamp and
and logic
logic version
ensure that
that if
if the
the model
model is
is
updated in
in the
the future,
future, this
this decision
decision can
can be
be traced
traced to
to the
the exact
exact version
of the
the AI
Al logic
logic used
used at
at that
that time.
time. This
This
updated
version of
level of
of detail
detail in
in documenting
documenting the
the conclusion
conclusion ensures
ensures the
the system’s
system'’s decision-making
decision-making process
process is
is auditable
auditable
level
and
justifiable, helping
validation and
and justifiable,
helping with
with both
both clinical
clinical validation
and legal
legal defense
defense of
of the
the decision
decision if
if needed.
needed.

Review
Review and
and Traceability
Traceability Module
Module
This final
final module
module supports
supports human
human oversight
oversight and
and integration
integration with
external records.
records. It
It formats
formats the
the
This
with external
collected
collected information
information for
for review
review by
by clinicians,
clinicians, legal
legal experts,
experts, or
or regulators,
regulators, and
and logs
logs any
any human
human interventions
interventions

4

or
or comments.
comments. It
It is
is essential
essential for
for post-hoc
post-hoc audits,
audits, certification
certification defense,
defense, and
and compliance
compliance reviews.
reviews. Key
Key
components
components include:
include:
•« export_format
JSON, or
export_format –- The
The format
format or
or schema
schema used
used to
to export
export the
the audit
audit trail
trail (e.g.,
(e.g., JSON,
or a
a standardized
standardized
format
format like
like HL7
HL7 FHIR
FHIR for
for medical
medical records).
records). This
This allows
allows the
the data
data to
to be
be imported
imported into
into electronic
electronic health
health
record systems
systems or
or legal
legal audit
audit systems.
systems.
record
reviewer_notes –- A
A field
field for
for human
human experts
experts to
to add
add commentary.
commentary. For
For example,
example, a
a clinical
clinical reviewer
reviewer
•* reviewer_notes
might
might note
note “Confirmed
“Confirmed diagnosis
diagnosis of
of Panic
Panic Disorder
Disorder on
on evaluation”
evaluation” and
and a
a legal
legal reviewer
reviewer might
might note
note
“Meets
ADA Title
ACAA criteria
AI’s conclusion
“Meets ADA
Title II
II &
& ACAA
criteria for
for service
service animal
animal accommodation”
accommodation” to
to affirm
affirm the
the Al's
conclusion in
in
human terms.
terms.
human
override_decision –
- Records
Records if
if a
a human
human overrides
overrides or
or adjusts
adjusts the
the Al's
conclusion. For
For instance,
instance, a
a
•+ override_decision
AI’s conclusion.
clinician
“Not eligible
with an
clinician could
could change
change the
the conclusion
conclusion to
to “Not
eligible –- symptoms
symptoms not
not severe
severe enough”
enough” with
an
explanation.
If
this can
false |.
explanation.
If no
no override,
override, this
can be
be null
null or
or|false

•« uncertainty_flags
AI (e.g.,
uncertainty_flags –- Any
Any flags
flags raised
raised either
either by
by the
the Al
(e.g., low
low confidence
confidence in
in some
some answer,
answer, or
or
missing info
info like
like duration
duration of
of condition)
condition) or
or by
by the
the reviewer.
reviewer. These
These flags
flags highlight
highlight what
what needs
needs careful
careful
missing
attention. For
For example,
example, “flag:
“flag: symptom_duration_unclear”
might indicate
indicate the
the AI
Al noticed
noticed the
the user
user didn’t
didn't
attention.
symptom_duration_unclear” might
specify
specify how
how long
long symptoms
symptoms have
have persisted
persisted (relevant
(relevant for
for qualifying
qualifying as
as a
a long-term
long-term disability
disability under
under
CRPD).
CRPD).
audit_tags –- Metadata
Metadata tags
tags for
for context,
context, such
such as:
as:
•+ audit_tags
jurisdiction –- Which
Which legal
legal framework
framework was
was applied
applied (e.g.,
(e.g., | "US-ADA/ACAA"
"US-ADA/ACAA",, "EU-EAA/CRPD"
"EU-EAA/CRPD"
).
This
•« jurisdiction
). This
is crucial
crucial if
if the
the system
system is
is used
used globally
globally –- it
it notes
notes which
which laws
laws were
were referenced
referenced in
in the
the evaluation.
evaluation.
is
•* model_version
AI model
a
model_version –- The
The Al
model or
or fallback
fallback used
used (e.g.,
(e.g., | "GPT4-PsyDiag-v2"
"GPT4-PsyDiag-v2" or
|or "rules_v1"
"rules_v1" if
|ifa

rule-based
AI uncertainty).
rule-based fallback
fallback was
was applied
applied due
due to
to Al
uncertainty).
•« compliance_check
compliance_check –- Tags
Tags indicating
indicating if
if special
special compliance
compliance modules
modules were
were used
used (e.g.,
(e.g., a
a HIPAA/GDPR
HIPAA/GDPR
privacy check).
check).
privacy
review_timestamp –- When
the human
human review
review or
or export
export took
took place.
place.
•* review_timestamp
When the
•+ reviewer_id
reviewer_id –- An
An identifier
identifier for
for the
the human
human reviewer
reviewer (could
(could be
be an
an employee
employee ID
ID or
or clinician
clinician license
license
number,
who conducted
number, etc.,
etc., possibly
possibly hashed
hashed for
for privacy)
privacy) who
conducted the
the review
review or
or override.
override.
Example
Example Entry:
Entry:

{
"export_format":
"export_format": "FHIR-JSON",
"FHIR-JSON",
"reviewer_notes":
"reviewer_notes": "Clinical
"Clinical reviewer
reviewer (Dr.
(Dr. Smith)
Smith) verified
verified panic
panic disorder
disorder
diagnosis and
and agrees
agrees PSD
PSD could
could assist.
assist. Legal
Legal reviewer
reviewer notes
notes ADA
ADA Title
Title II
II &
& ACAA
ACAA
diagnosis
criteria met,
met, EAA/CRPD
EAA/CRPD alignment
alignment confirmed.",
confirmed.",
criteria
"override_decision":
"override_decision": null,
null,
"uncertainty_flags":
"uncertainty_flags": ["symptom_duration_unclear"],
["symptom_duration_unclear"],
"audit_tags": {{
"audit_tags":
"jurisdiction": "US
"US (ADA/ACAA)",
(ADA/ACAA)",
"jurisdiction":

"model_version":
"model_version": "GPT4-PSD-v1.2",
"GPT4-PSD-v1.2",
"compliance_check":
"compliance_check": "GDPR_OK"
"GDPR_OK"
},
b
"review_timestamp": "2025-06-01T13:00:00Z",
"2025-06-01T13:00:00Z",
"review_timestamp":
"reviewer_id":
"reviewer_id": "clinician_5678"
"clinician_5678"
}

5

In
which could
In this
this example,
example, the
the entire
entire audit
audit trail
trail is
is prepared
prepared for
for export
export in
in aa standard
standard format
format (FHIR-JSON,
(FHIR-JSON, which
could
integrate
with healthcare
integrate with
healthcare record
record systems).
systems). The
The reviewer_notes
reviewer_notes field
field contains
contains input
input from
from human
human experts:
experts: a
a
clinician confirmed
confirmed the
the AI’s
Al's findings,
findings, and
and a
a legal
legal expert
expert cross-checked
cross-checked that
that the
the recommendation
recommendation complies
complies
clinician
with
ADA and
and ACAA
requirements. They
They also
also note
note alignment
alignment with
with EU/CRPD
EU/CRPD principles,
principles, ensuring
ensuring that
that if
if this
this
with ADA
ACAA requirements.
record
Act’s intent
record is
is used
used in
in Europe,
Europe, it
it meets
meets the
the European
European Accessibility
Accessibility Act's
intent of
of accessibility
accessibility and
and CRPD’s
CRPD's
nondiscrimination
was no
AI’s decision
nondiscrimination principles.
principles. There
There was
no override
override of
of the
the Al's
decision (the
(the override_decision
override_decision is
is null),
null),
indicating
indicating the
the reviewers
reviewers concur.
concur. However,
However, an
an uncertainty
uncertainty flag
flag is
is logged
logged –- the
the AI
Al flagged
flagged that
that the
the duration
duration
of symptoms
symptoms wasn't
clear, which
is relevant
relevant because
because ADA
and CRPD
CRPD typically
typically consider
consider disabilities
disabilities that
that are
are
of
wasn’t clear,
which is
ADA and
ongoing. A
A human
human might
might follow
follow up
up on
on this
this detail.
detail. The
The audit_tags
audit_tags mark
mark the
the jurisdiction
as U.S.
U.S. (so
(so ADA/ACAA
ADA/ACAA
ongoing.
jurisdiction as
were
which AI
version was
was used,
well as
were the
the basis
basis of
of the
the decision)
decision) and
and note
note which
Al model
model version
used, as
as well
as indicating
indicating aa GDPR
GDPR
compliance
was improperly
compliance check
check passed
passed (no
(no personal
personal data
data was
improperly stored).
stored). The
The timestamps
timestamps and
and reviewer
reviewer ID
ID
provide an
an audit
audit trail
trail of
of who
who reviewed
reviewed the
the case
case and
and when,
when, adding
adding accountability.
accountability.
provide
This
AI’s output
This Review
Review and
and Traceability
Traceability module
module ensures
ensures that
that the
the Al's
output is
is traceable
traceable and
and verifiable
verifiable by
by humans.
humans. It
It
supports exporting
exporting a
a comprehensive
comprehensive report
report that
that can
can be
be attached
attached to
to medical
medical records
records or
or legal
legal files,
files, and
and it
it
supports
documents any
any human
human oversight
oversight actions.
actions. This
This dual-layer
dual-layer (AI
(AI decision
decision +
+ human
human review)
review) approach
approach is
is ethically
ethically
documents
sound
sound –- it
it keeps
keeps a
a human
human in
in the
the loop
loop for
for important
important certification
certification decisions
decisions –- and
and legally
legally compliant
compliant –- it
it
creates
was made.
creates a
a defensible
defensible record
record that
that shows
shows due
due diligence
diligence in
in how
how the
the PSD
PSD eligibility
eligibility decision
decision was
made.

Conclusion
Conclusion
The
The proposed
proposed audit
audit trail
trail documentation
documentation model
model provides
provides aa clear,
clear, structured,
structured, and
and multi-layered
multi-layered record
record of
of
PSD
PSD eligibility
eligibility evaluations
evaluations by
by GPT-based
GPT-based systems.
systems. By
By logging
logging inputs,
inputs, interpretive
interpretive mappings,
mappings, decision
decision logic,
logic,
and review
review actions,
actions, it
it achieves
achieves a
a high
high degree
degree of
of transparency
transparency and
and accountability.
accountability. The
The inclusion
inclusion of
of
and
jurisdiction-specific
legal references
references (ADA,
(ADA, ACAA,
ACAA, EAA,
EAA, CRPD)
CRPD) at
at each
each stage
stage ensures
ensures that
that the
the system’s
system’s
jurisdiction-specific legal
reasoning
reasoning aligns
aligns with
with the
the relevant
relevant laws
laws and
and definitions
definitions of
of disability
disability and
and accommodation
accommodation in
in different
different regions.
regions.
This
AI is
“aware” of
This not
not only
only helps
helps in
in real-time
real-time decision
decision quality
quality (the
(the Al
is “aware”
of the
the legal
legal context)
context) but
but also
also in
in post-hoc
post-hoc
audits, where
every step
step from
from user
user input
input to
to final
final recommendation
recommendation can
can be
be retraced
retraced and
and justified
with
audits,
where every
justified with
4
6
evidence 4 6 .. The
The model’s
model's structured,
structured, JSON-like
format (with
(with examples
examples provided)
provided) demonstrates
demonstrates how
how it
it
evidence
JSON-like format
can
can be
be directly
directly implemented
implemented in
in AI
Al systems
systems and
and also
also easily
easily reviewed
reviewed by
by humans.
humans. Overall,
Overall, this
this audit
audit trail
trail
model
model supports
supports an
an ethically
ethically responsible
responsible and
and legally
legally robust
robust approach
approach to
to using
using AI
Al in
in psychiatric
psychiatric service
service
dog eligibility
eligibility determinations
determinations –- fostering
fostering trust,
trust, ensuring
ensuring compliance,
compliance, and
and ultimately
ultimately protecting
protecting the
the rights
rights of
of
dog
individuals with
with disabilities
disabilities in
in the
the U.S.,
U.S., EU,
EU, and
and worldwide.
individuals
worldwide.

11 The
Audit Trails
The Significance
Significance of
of Audit
Trails in
in Healthcare:
Healthcare: Enhancing
Enhancing Data
Data Oversight
Oversight and
and Protecting
Protecting Patient
Patient Privacy
Privacy ||
Simbo AI
Al -- Blogs
Blogs
Simbo

https://www.simbo.ai/blog/the-significance-of-audit-trails-in-healthcare-enhancing-data-oversight-and-protecting-patienthttps://www.simbo.ai/blog/the-significance-of-audit-trails-in-healthcare-enhancing-data-oversight-and-protecting-patientprivacy-324269/
privacy-324269/

14
CFR §8382.3-Whatdo
382.3 - What do the
14CFR
the terms
terms in
in this
this rule
rule mean?
mean? || Electronic
Electronic Code
Code of
of Federal
Federal Regulations
Regulations (e(eCFR)
CFR) || US
US Law
Law || LII
LII// Legal
Legal Information
Information Institute
Institute
2

3

5

https://www.law.cornell.edu/cfr/text/14/382.3
https://www.law.cornell.edu/cfr/text/14/382.3
4
4

Legal
Legal protections
protections for
for assistance
assistance dogs
dogs lacking
lacking in
in EU
EU countries
countries and
and Lithuania
Lithuania || liberties.eu
liberties.eu

https://www.liberties.eu/en/stories/legal-regulation-assistance-dogs-eu-and-lithuania/44929
https://www.liberties.eu/en/stories/legal-regulation-assistance-dogs-eu-and-lithuania/44929

6

6

ADA
ADA Title
Title II
II Action
Action Guide
Guide

https://www.adaactionguide.org/ada-title-ii-requirements
https://www.adaactionguide.org/ada-title-ii-requirements

7

