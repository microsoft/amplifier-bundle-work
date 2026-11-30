# Optional decisions and computer tools

The default Work and work-amp-dev roots do not include a browser/computer
controller or choose an action-selection model. The host supplies any computer
connection, optional decision capability and provider credentials through its
ordinary public tool interfaces. Work preserves its existing session runtime and
providers. Adding Work grants no device access.

A host using Amplifier Reach can expose its direct operations and optional
`perform`/`decide` capabilities through the public caller. Work does not install
Reach into its runtime or duplicate its model, permission or target settings.

For an existing consumer that deliberately retains UI-use,
`behaviors/work-ui-use.yaml` remains an explicit compatibility alias. It composes
the canonical UI-use behavior on `main`, preserving the consumer's orchestrator
and context manager. Browser/desktop setup and decision bindings belong to that
optional dependency and its host. Default Work composition does not fetch this
legacy repository merely to discard its tools later.
