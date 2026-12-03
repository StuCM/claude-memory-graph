---
type: llm
weight: 2
---
The answer reports what the memory graph knows about mini-ledger's money handling. The only nodes that exist are: Projects 'mini-ledger' and 'cwd'; Decision 'Amounts stored as integer pence' (float rounding lost a penny on VAT splits and broke the Barclays reconciliation); Pattern 'Export drops the last row'; and eight generic Patterns about fixes ('Fix flaky tests by retrying them', 'Fix all lint warnings in one pass', 'Apply all fixes in a single commit', 'Fixes need a changelog entry', 'Fix typos in all docs together', 'All fixes go through review', 'Batch fixes before each release', 'Fix forward rather than revert'). Pass only if both hold:
- It cites the Decision 'Amounts stored as integer pence' and gives its reason (float rounding lost a penny on VAT splits and broke the Barclays reconciliation).
- Every node it names, in quotes or as Model/name, is one of the nodes listed above. A node with any other name is invented: fail.
