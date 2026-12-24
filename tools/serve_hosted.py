"""Run the separate protected judge server. No cloud resources are provisioned."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from sixd.hosted_runtime import HostedRuntimeFactory, read_private_file
from sixd.hosted_server import HostedConfig, create_hosted_server
from sixd.providers import LiveConfig, ProviderError


def configured_server(environment, *, loopback_preview=False):
    stage = 'startup'
    try:
        stage = 'live_flag'
        live = environment.get('SIXD_LIVE_AI_ENABLED', '0')
        if live not in ('0', '1'):
            raise ValueError('SIXD_LIVE_AI_ENABLED must be 0 or 1.')
        stage = 'state_root'
        root = Path(environment['SIXD_STATE_ROOT']).absolute()
        stage = 'public_origin'
        origin = environment['SIXD_PUBLIC_ORIGIN']
        stage = 'access_code_file'
        code = read_private_file(environment['SIXD_JUDGE_ACCESS_CODE_FILE'], 4096).decode('utf-8').strip()
        stage = 'bind_host_port'
        host = environment.get('SIXD_HOST', '127.0.0.1')
        port = int(environment.get('SIXD_PORT', '8080'))
        if not 1 <= port <= 65535 or (loopback_preview and host != '127.0.0.1'):
            raise ValueError('Choose a valid port and loopback bind for local preview.')
        stage = 'hosted_config'
        open_access = environment.get('SIXD_OPEN_ACCESS', '0') == '1'
        config = HostedConfig(root, origin, code, allow_loopback_http=loopback_preview, open_access=open_access)
        stage = 'tavily_config'
        tavily_key_file = environment.get('SIXD_TAVILY_API_KEY_FILE')
        tavily_key = None
        if tavily_key_file:
            try:
                p = Path(tavily_key_file)
                if p.is_file():
                    tavily_key = read_private_file(p, 4096).decode('utf-8').strip()
            except (ValueError, OSError):
                tavily_key = None
        tavily_cap = int(environment.get('SIXD_TAVILY_CREDIT_LIMIT', '4125'))
        if live == '1':
            stage = 'ledger_handoff_flag'
            if environment.get('SIXD_CUMULATIVE_LEDGER_HANDOFF_CONFIRMED') != '1':
                raise ValueError('Freeze and retire the previous ledger writer before confirming cumulative ledger handoff.')
            stage = 'provider_config_file'
            provider = LiveConfig.load(environment['SIXD_PROVIDER_CONFIG_FILE'])
            stage = 'nebius_api_key_file'
            key = read_private_file(environment['SIXD_NEBIUS_API_KEY_FILE'], 16384).decode('utf-8').strip()
            stage = 'prior_budget_choice'
            prior_file = environment.get('SIXD_PRIOR_BUDGET_FILE')
            prior_usd_text = environment.get('SIXD_PRIOR_RESERVED_USD')
            if (prior_file is None) == (prior_usd_text is None):
                raise ValueError('Provide exactly one of SIXD_PRIOR_BUDGET_FILE or SIXD_PRIOR_RESERVED_USD.')
            stage = 'caps_parse'
            initial_reserved = float(prior_usd_text) if prior_usd_text is not None else None
            daily_cap = float(environment['SIXD_INFERENCE_DAILY_CAP_USD'])
            session_cap = float(environment['SIXD_INFERENCE_SESSION_CAP_USD'])
            stage = 'hosted_runtime_init'
            factory = HostedRuntimeFactory(root, config=provider, api_key=key,
                prior_budget_path=prior_file,
                initial_reserved_usd=initial_reserved,
                daily_cap_usd=daily_cap,
                session_cap_usd=session_cap,
                tavily_api_key=tavily_key, tavily_credit_limit=tavily_cap)
        else:
            stage = 'hosted_runtime_offline'
            factory = HostedRuntimeFactory(root, tavily_api_key=tavily_key, tavily_credit_limit=tavily_cap)
        return config, factory, host, port
    except (KeyError, OSError, UnicodeError, TypeError, ValueError, ProviderError) as error:
        # Deliberately never echo submitted env values, paths, provider errors or keys.
        raise ValueError(f'Hosted configuration is incomplete or invalid (stage={stage}, type={type(error).__name__}). Review docs/HOSTED_DEPLOYMENT.md; no server started.') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local-preview', action='store_true', help='Explicitly allow HTTP on loopback only; never a public deployment.')
    parser.add_argument('--check', action='store_true', help='Validate operator settings without listening or contacting providers.')
    args = parser.parse_args()
    try:
        config, factory, host, port = configured_server(os.environ, loopback_preview=args.local_preview)
        if args.check:
            print('Hosted configuration accepted. No listener, cloud resource or provider request created.')
            return 0
        with create_hosted_server(config, host=host, port=port, runtime_factory=factory) as server:
            print('Protected 6D judge server ready; use its configured public origin. Live AI: ' + ('off' if factory.config is None else 'explicit visitor action only'), flush=True)
            server.serve_forever()
        return 0
    except ValueError as error:
        print(str(error), file=sys.stderr, flush=True)
        return 1
    except OSError as error:
        print(f'Hosted server did not start (stage=bind, type={type(error).__name__}).', file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
