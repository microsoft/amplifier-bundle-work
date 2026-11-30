from pathlib import Path
import pytest
import amplifier_foundation as foundation

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
@pytest.mark.parametrize('root', ['bundle.md', 'bundles/work-amp-dev.md'])
async def test_default_work_composes_without_fetching_legacy_controller(root, tmp_path, monkeypatch):
    monkeypatch.setenv('AMPLIFIER_HOME', str(tmp_path / 'shared'))
    monkeypatch.chdir(tmp_path)
    original = foundation.BundleRegistry.__init__
    attempted = []
    def init(registry, *args, **kwargs):
        prior = kwargs.get('include_source_resolver')
        def resolve(source):
            attempted.append(source)
            assert 'amplifier-bundle-ui-use' not in source
            assert 'amplifier-bundle-computer-use' not in source
            return prior(source) if prior else None
        kwargs['include_source_resolver'] = resolve
        original(registry, *args, **kwargs)
    monkeypatch.setattr(foundation.BundleRegistry, '__init__', init)
    work = await foundation.load_bundle(str(ROOT / root), strict=True)
    work.resolve_pending_context()
    assert attempted, 'Exercise actual include resolution, not only the root YAML'
    assert not {'tool-ui-use', 'tool-computer-use'} & {row['module'] for row in work.tools}
    assert not {'hook-computer-use', 'hooks-decision-models'} & {row['module'] for row in work.hooks}
    assert not any(key.startswith(('ui-use:', 'ui-use-behavior:', 'computer-use:')) for key in work.context)
    assert {'tool-delegate', 'tool-transcript', 'tool-bash', 'tool-apply-patch'} <= {row['module'] for row in work.tools}
    assert work.instruction.strip() == '@work:context/system.md'
    assert not work.providers


@pytest.mark.asyncio
async def test_explicit_legacy_alias_preserves_host_runtime_and_providers(tmp_path, monkeypatch):
    monkeypatch.setenv('AMPLIFIER_HOME', str(tmp_path / 'shared'))
    monkeypatch.chdir(tmp_path)
    work = foundation.Bundle(name='host', session={'orchestrator': {'module': 'existing-loop'},
        'context': {'module': 'existing-context'}}, providers=[{'module': 'provider-test'}])
    prior_session, prior_providers = work.session, work.providers
    for name in ('work-ui-use',):
        work = work.compose(await foundation.load_bundle(str(ROOT / 'behaviors' / (name+'.yaml')), strict=True))
    assert work.session == prior_session and work.providers == prior_providers
    ui = next(row for row in work.tools if row['module'] == 'tool-ui-use')
    assert ui['config']['selection'] == {'browser': {'mode': 'standard'}, 'computer': {'mode': 'standard'}}
    assert ui['config']['programmatic_dispatch'] is True
    assert 'hooks-decision-models' not in {row['module'] for row in work.hooks}
    assert 'tool-computer-use' not in {row['module'] for row in work.tools}
    # Desktop execution is a separate opt-in, not an implicit Work dependency.
    ui_source = Path(work.source_base_paths['ui-use-behavior'])
    computer_behavior = ui_source / 'computer.yaml'
    if not computer_behavior.is_file():
        computer_behavior = ui_source / 'behaviors/computer.yaml'
    desktop = work.compose(await foundation.load_bundle(str(computer_behavior), strict=True))
    assert desktop.session == prior_session and desktop.providers == prior_providers
    assert next(row for row in desktop.tools if row['module'] == 'tool-computer-use')['config']['observed_control'] is True
