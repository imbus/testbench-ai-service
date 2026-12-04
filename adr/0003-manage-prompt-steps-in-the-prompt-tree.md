---
status: accepted
---

# Prompt steps are managed in the prompt tree, not in the variant settings

Prompt authors could add, rename, move and remove prompt steps only in the variant settings
pane, while the prompt tree showed the steps' messages but no step actions. Steps are now nodes
of their own in the prompt tree, under their variant, and are created, edited, moved and
removed there; the variant settings pane no longer manages steps. That puts a step's actions in
the same place as its messages, which is where an author works on a step anyway. Clicking a
step opens a step pane for its step name (validated as the author types) and its model (empty
means the variant's model). Moving a step changes its position in `prompt.yaml`, and therefore
the order the steps run in (ADR 0001).

Renaming a step that other steps read as `steps.<name>` or `steps["<name>"]` asks whether to
rewrite those references. On yes, only references in inline messages and in template files that
no other variant uses are rewritten. A template file that another variant shares stays
untouched and is named in the dialog, because that variant may have a step of the old name
that the reference rightly reads.

## Behaviour

- **Add:** "+ step" is the last entry under a variant. It opens a name field in the tree,
  prefilled with `step_<n>` and validated as the author types (identifier, unique in the
  variant). Escape cancels. Enter appends the step with one empty `user` message and opens that
  message. A variant that still has plain messages turns them into `step_1` first.
- **Move:** up and down arrows appear on hover. Up is disabled on the first step, down on the
  last. A reference that now points to a later step is flagged by the lint at once.
- **Remove:** a bin appears on hover and is disabled, with a tooltip, on a variant's last step.
  A short confirmation is asked only when the step has content: a message that is not empty, or
  a later step reading its output. The dialog names both. Removing never turns a variant back
  into plain messages.
- **Rename:** the question about references comes when the new name is committed (Enter or
  leaving the field), and only if references exist. On no, only the step is renamed and the lint
  flags the references that are now broken.
- A step without a message is a lint error, and the draft cannot be saved with one.

## Considered Options

- **Keep step actions in the variant settings pane** and only make them easier to find.
  Rejected: authors would still switch between the tree, where messages live, and the pane,
  where steps live.
- **Offer the actions in both places.** Rejected: two ways to do one thing, and two places to
  keep in sync.
- **Edit name and model inline in the tree.** Rejected: live validation and the model picker
  need room, and the tree already follows "click a node, edit it on the right".
- **Flag broken references only, never rewrite them.** Rejected: authors asked to have them
  carried along on rename.
- **Rewrite references in shared template files too.** Rejected: it can silently break another
  variant that reads a step of the old name.
- **Drag and drop for moving.** Deferred: arrows first, drag and drop can be added later.
- **Always confirm a removal.** Rejected: a freshly added, still empty step should go without a
  question.

## Consequences

- The tree's step nodes need a selection type of their own and a step pane; `VariantPane`
  loses its step list.
- A rename needs to find step references in the draft on the client, in both forms the server's
  `step_references` reads, and to know which template files other variants share.
- `docs/web-console/prompts.md` and the screenshots of the prompt editor must be updated with
  the implementation.
