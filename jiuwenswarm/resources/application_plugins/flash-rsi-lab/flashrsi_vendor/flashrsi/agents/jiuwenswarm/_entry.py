"""Private bootstrap; native imports must come from the selected Snapshot."""

import json
import hashlib
import os
import shutil
import sys
import tempfile
from importlib.machinery import ModuleSpec
from importlib.metadata import version
from importlib.util import spec_from_file_location
from pathlib import Path


def _load_platform_fs():
    mod = sys.modules.get("_flashrsi_runtime_platform_fs")
    if mod is not None:
        return mod
    target = Path(__file__).resolve().parents[4] / "runtime" / "platform_fs.py"
    spec = spec_from_file_location("_flashrsi_runtime_platform_fs", target)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load platform_fs from {target}")
    mod = __import__("importlib.util", fromlist=["module_from_spec"]).module_from_spec(spec)
    sys.modules["_flashrsi_runtime_platform_fs"] = mod
    spec.loader.exec_module(mod)
    return mod


def install_equipment_for_experiment(workspace, packages):
    """Isolated test-only bootstrap; registration is not proof of loading.

    Not called by main or available through the production native adapter.
    A caller must independently authenticate and classify all supplied bytes.
    """
    root = Path(workspace)
    temporary = Path(tempfile.gettempdir()).resolve()
    if not root.is_absolute() or not root.is_dir() or root.is_symlink() or not root.resolve().is_relative_to(temporary):
        raise ValueError('isolated workspace must be under the temporary directory')
    from jiuwenswarm.common.utils import get_user_workspace_dir
    from jiuwenswarm.server.runtime.extension_package_manager import get_local_root, install_plugin_package, install_agent_template
    if Path(get_user_workspace_dir()).resolve() != root.resolve():
        raise ValueError('isolated workspace does not match native data directory')
    if not isinstance(packages, list) or len(packages) > 20:
        raise ValueError('invalid equipment list')
    spec = spec_from_file_location('_flashrsi_equipment_materialize', Path(__file__).with_name('equipment_materialize.py'))
    module = __import__('importlib.util', fromlist=['module_from_spec']).module_from_spec(spec)
    spec.loader.exec_module(module)
    receipts = []
    for package in packages:
        if not isinstance(package,dict) or set(package) != {'kind','id','listing','contents'}:
            raise ValueError('invalid equipment package')
        kind = package['kind']
        native_kind = {'plugin':'plugin_packages','agent_template':'agent_templates'}.get(kind)
        if native_kind is None:
            raise ValueError('unsupported equipment kind')
        shelf = get_local_root(native_kind)
        if not shelf.resolve().is_relative_to(root.resolve()):
            raise ValueError('equipment shelf outside isolated workspace')
        shelf.mkdir(mode=0o700,parents=True,exist_ok=True)
        receipt = module.materialize_equipment(shelf / package['id'],kind=kind,equipment_id=package['id'],
                                              listing=package['listing'],contents=package['contents'])
        (install_plugin_package if kind == 'plugin' else install_agent_template)({'id':package['id']})
        receipts.append({**receipt,'status':'registered_not_loaded'})
    return receipts


def _preserve_no_proxy(env_file: Path, inherited: dict[str, str]) -> None:
    """Retain inherited bypass entries across the native runtime's dotenv reloads."""
    if not any(inherited.values()):
        return
    text = env_file.read_text(encoding='utf-8') if env_file.is_file() else ''
    values = []
    for line in text.splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            if key.strip() in ('NO_PROXY', 'no_proxy'):
                values.append(value.strip().strip('"\''))
    values.extend(inherited.get(key, '') for key in ('NO_PROXY', 'no_proxy'))
    entries = []
    for value in values:
        for entry in value.replace(';', ',').replace(' ', ',').split(','):
            entry = entry.strip()
            if entry and entry not in entries:
                entries.append(entry)
    if not entries:
        return
    env_file.parent.mkdir(parents=True, exist_ok=True)
    with env_file.open('a', encoding='utf-8') as stream:
        if text and not text.endswith('\n'):
            stream.write('\n')
        value = json.dumps(','.join(entries), ensure_ascii=True)
        stream.write(f'NO_PROXY={value}\nno_proxy={value}\n')


class _SingleAgentModules:
    """Load the editable modules before their installed parent packages import them.

    Also resolves candidate-authored ``jiuwen_extensions`` modules directly from
    ``runtime`` without adding ``runtime`` to ``sys.path`` — adding ``runtime``
    to ``sys.path`` causes ``PathFinder`` to hijack PEP 660 editable installs of
    ``jiuwenswarm`` / ``openjiuwen`` as empty PEP 420 namespace packages.
    """

    def __init__(self, runtime: Path):
        self.runtime = Path(runtime)
        self.paths = {}
        for name in (
            "jiuwenswarm.agents.harness.common.prompt.prompt_builder",
            "openjiuwen.core.single_agent.agents.react_agent",
        ):
            source = self.runtime.joinpath(*name.split(".")).with_suffix(".py")
            if not source.is_file():
                raise ValueError(f"Snapshot is missing {source.relative_to(self.runtime)}")
            self.paths[name] = source

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self.paths:
            return spec_from_file_location(fullname, self.paths[fullname])
        if fullname == "jiuwen_extensions" or fullname.startswith("jiuwen_extensions."):
            return self._find_extension_spec(fullname)
        return None

    def _find_extension_spec(self, fullname: str):
        parts = fullname.split(".")
        base = self.runtime.joinpath(*parts)
        init_py = base / "__init__.py"
        if init_py.is_file():
            return spec_from_file_location(
                fullname,
                init_py,
                submodule_search_locations=[str(base)],
            )
        module_py = base.with_suffix(".py")
        if module_py.is_file():
            return spec_from_file_location(fullname, module_py)
        if base.is_dir():
            spec = ModuleSpec(fullname, loader=None, is_package=True)
            spec.submodule_search_locations = [str(base)]
            return spec
        return None


_SUPPORTED_PACKAGE_VERSIONS = {
    "workswarm": frozenset({"0.2.8", "0.2.9"}),
    "openjiuwen": frozenset({"0.1.20", "0.1.21"}),
}


def _validate_package_versions(
    *,
    environment_runtime: dict | None = None,
    version_lookup=version,
) -> None:
    """Validate installed native packages against the pinned runtime or supported set."""
    pinned: dict[str, str] = {}
    if isinstance(environment_runtime, dict):
        for item in environment_runtime.get("distributions") or ():
            if (
                isinstance(item, dict)
                and isinstance(item.get("name"), str)
                and isinstance(item.get("version"), str)
            ):
                pinned[item["name"]] = item["version"]
    for package, supported in _SUPPORTED_PACKAGE_VERSIONS.items():
        actual = version_lookup(package)
        if package in pinned:
            if actual != pinned[package]:
                raise ValueError(f"JiuwenSwarm requires {package}=={pinned[package]}")
            continue
        if actual not in supported:
            expected = ", ".join(sorted(supported))
            raise ValueError(
                f"JiuwenSwarm requires {package} in {{{expected}}}, got {actual}"
            )


def main():
    files = Path(sys.argv.pop(1))
    runtime = files / "runtime"
    inherited_no_proxy = {key: os.environ.get(key, '') for key in ('NO_PROXY', 'no_proxy')}
    # Init uses native template/layout handling without interactive setup. Keep
    # stdout exclusively for the native SDK protocol, including during imports.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as protocol:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        try:
            raw_task=os.environ.pop('FLASHRSI_TASK_EQUIPMENT_JSON',None)
            info=json.loads(raw_task) if raw_task is not None else None
            if info is not None:
                if not isinstance(info,dict) or set(info)!={'plugin','call_root','environment'} or not isinstance(info['environment'],dict):
                    raise ValueError('invalid task equipment')
                runtime_spec=spec_from_file_location('_flashrsi_runtime_fingerprint',Path(__file__).with_name('runtime_fingerprint.py'))
                runtime_probe=__import__('importlib.util',fromlist=['module_from_spec']).module_from_spec(runtime_spec)
                runtime_spec.loader.exec_module(runtime_probe)
                runtime_probe.validate_runtime(info['environment'].get('runtime'))
            # Earlier Snapshots carried complete packages and resolve all imports
            # from those trees. New seeds override just the two single-agent modules.
            if any(
                (runtime / name / "__init__.py").is_file()
                for name in ("jiuwenswarm", "openjiuwen")
            ):
                sys.path.insert(0, str(runtime))
                for name in ("jiuwenswarm", "openjiuwen"):
                    package = files / "runtime" / name
                    if not (package / "__init__.py").is_file():
                        raise ValueError(f"Snapshot must contain native {name} source")
                    module = __import__(name)
                    if (
                        Path(module.__file__).resolve()
                        != (package / "__init__.py").resolve()
                    ):
                        raise ValueError(f"{name} was imported outside the Snapshot")
            else:
                _validate_package_versions(
                    environment_runtime=info["environment"].get("runtime")
                    if info is not None
                    else None,
                )
                sys.meta_path.insert(0, _SingleAgentModules(runtime))
            from jiuwenswarm.common.utils import (
                get_agent_skills_dir,
                get_env_file,
                get_user_workspace_dir,
                prepare_workspace,
            )

            prepare_workspace(
                overwrite=False,
                workspace_dir=get_user_workspace_dir(),
                migrate_config=False,
            )
            _preserve_no_proxy(get_env_file(), inherited_no_proxy)
            if info is not None:
                loader_spec=spec_from_file_location('_flashrsi_frozen_plugin',Path(__file__).with_name('frozen_plugin.py'))
                loader=__import__('importlib.util',fromlist=['module_from_spec']).module_from_spec(loader_spec)
                loader_spec.loader.exec_module(loader)
                registration=loader.install_frozen_plugin(Path(get_user_workspace_dir()),info['plugin'],info['call_root'])
                data_dir=Path(os.environ['JIUWENSWARM_DATA_DIR'])
                config_bytes=(data_dir/'config/config.yaml').read_bytes()
                environment_bytes=json.dumps(info['environment'],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
                receipt={'schema':'workswarm.task-environment-receipt.v1','environment_sha256':hashlib.sha256(environment_bytes).hexdigest(),
                         'native_config_sha256':hashlib.sha256(config_bytes).hexdigest(),'plugin':registration}
                fd = _load_platform_fs().open_private_create_excl(data_dir / 'task-environment-receipt.json')
                with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as stream:json.dump(receipt,stream,ensure_ascii=False,sort_keys=True)
            # Experimental only: the parent has explicitly enabled a private,
            # temporary frozen bundle. Registration does not attest loading or
            # provenance and never participates in the production gate.
            experimental=os.environ.pop('FLASHRSI_EXPERIMENTAL_EQUIPMENT_JSON',None)
            if experimental is not None:
                info=json.loads(experimental)
                loader_spec=spec_from_file_location('_flashrsi_experimental_frozen_plugin',Path(__file__).with_name('experimental_frozen_plugin.py'))
                loader=__import__('importlib.util',fromlist=['module_from_spec']).module_from_spec(loader_spec)
                loader_spec.loader.exec_module(loader)
                contents=loader.load_plugin(info)
                receipts=install_equipment_for_experiment(Path(get_user_workspace_dir()),
                    [{'kind':'plugin','id':info['id'],'listing':info['listing'],'contents':contents}])
                data_dir=Path(os.environ['JIUWENSWARM_DATA_DIR'])
                if not data_dir.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
                    raise ValueError('experimental host must be temporary')
                receipt_path=data_dir/'rsi-experimental-registration.json'
                fd = _load_platform_fs().open_private_create_excl(receipt_path)
                with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as stream:json.dump(receipts[0],stream,ensure_ascii=False,sort_keys=True)
            if (files / "skills").is_dir():
                shutil.copytree(
                    files / "skills", get_agent_skills_dir(), dirs_exist_ok=True
                )
            from jiuwenswarm.channels.process_cli.main import main as native_main

        except Exception as error:
            # Preserve initialization errors in the native result envelope.
            request = json.loads(sys.stdin.readline())
            schema_version = request.get("schema_version", "0.1")
            if schema_version not in ("0.1", "0.2"):
                schema_version = "0.1"
            print(
                json.dumps(
                    {
                        "schema_version": schema_version,
                        "type": "result",
                        "sequence": 0,
                        "request_id": request["request_id"],
                        "session_id": None,
                        "status": "failed",
                        "exit_code": 1,
                        "output": "",
                        "usage": {},
                        "error": {
                            "code": "BOOTSTRAP_FAILED",
                            "message": f"{type(error).__name__}: {error}",
                        },
                    }
                ),
                file=protocol,
                flush=True,
            )
            raise SystemExit(1)
        sys.stdout.flush()
        os.dup2(protocol.fileno(), sys.stdout.fileno())
        native_main()


if __name__ == "__main__":
    main()
