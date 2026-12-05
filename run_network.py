"""Run six distinct Fetch.ai agents in one Bureau and one terminal."""
import argparse
import asyncio
import html
import json
import logging
import logging.handlers
import os
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

from config import BUREAU_PORT, DB_PATH, ROOT, STATE_PATH, VERSION, validate_live_config
from medstock_control import NetworkLock, _check_port, dependency_problems


def validate():
    validate_live_config()
    problems = dependency_problems()
    if problems:
        raise RuntimeError('Requirements need updating: ' + '; '.join(problems) + '. Run INSTALL_MEDSTOCK.cmd.')
    if DB_PATH.exists():
        with sqlite3.connect(f'file:{DB_PATH.resolve().as_posix()}?mode=ro', uri=True) as db:
            for table in ('items', 'usage', 'lots'):
                db.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
    _check_port(BUREAU_PORT)


def build_network(*, mailbox=True, loop=None):
    from uagents import Bureau
    from uagents.registration import BatchAlmanacApiRegistrationPolicy
    from coordinator import create_coordinator
    from forecast_agent import create_forecast
    from shortage_agent import create_shortage
    from supplier import create_supplier
    from config import SUPPLIERS
    from state_store import StateStore
    store = StateStore(STATE_PATH)
    coordinator, runtime = create_coordinator(mailbox=mailbox, loop=loop, store=store)
    agents = [coordinator, create_forecast(mailbox=mailbox, loop=loop),
              create_shortage(mailbox=mailbox, loop=loop)]
    agents.extend(create_supplier(name, mailbox=mailbox, loop=loop, store=store) for name in SUPPLIERS)
    bureau = Bureau(agents=agents, port=BUREAU_PORT, loop=loop, network='mainnet',
                    registration_policy=BatchAlmanacApiRegistrationPolicy(), shutdown_timeout=8)

    @coordinator.on_event('startup')
    async def ready(ctx):
        status_call = runtime.calls(ctx, coordinator.address, ctx.session)[3]
        rows = await status_call()
        count = sum(row['status'] == 'responding' for row in rows)
        ctx.logger.info('LOCAL NETWORK CHECK: %s/6 agents responded', count)
        for row in rows:
            ctx.logger.info('  %s: %s', row['name'], row['status'])
        ctx.logger.info('Use your existing @drpill chat in ASI:One. Ask: Which agents are available?')
    return bureau, runtime, agents


def configure_logging(agents):
    folder = ROOT / 'logs'
    folder.mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(folder / 'medstock.log', maxBytes=2_000_000,
                                                  backupCount=3, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s [%(name)s] %(levelname)s %(message)s'))
    root = logging.getLogger()
    root.addHandler(handler)
    # SDK loggers have propagate=False; attach one file handler to those explicitly.
    for name, value in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(value, logging.Logger) and not value.propagate:
            if handler not in value.handlers:
                value.addHandler(handler)
    return handler


def write_agent_links(agents):
    """Local operator directory: exact profile and inspector links, never fake status."""
    rows = []
    friendly = ['MedStock', 'Forecast', 'Shortage Watch', 'MedLine Direct', 'ValueMed Supply', 'QuickCare Dist']
    for name, agent in zip(friendly, agents):
        profile = f'https://agentverse.ai/agents/details/{agent.address}/profile'
        inspector = f'https://agentverse.ai/inspect/?uri={quote(f"http://127.0.0.1:{BUREAU_PORT}", safe="")}&address={agent.address}'
        rows.append({'name': name, 'address': agent.address, 'profile': profile, 'inspector': inspector})
    (ROOT / 'logs' / 'agent-links.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
    cards = ''.join(f'<article><h2>{html.escape(r["name"])}</h2><p><a href="{html.escape(r["profile"], quote=True)}">Agentverse profile</a> · <a href="{html.escape(r["inspector"], quote=True)}">Connect mailbox</a></p><code>{r["address"]}</code></article>' for r in rows)
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MedStock agents</title><style>body{font:16px system-ui;margin:40px auto;max-width:1000px;padding:20px;background:#f5faf8;color:#12332d}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:18px}article{background:white;border:1px solid #cfe0da;border-radius:14px;padding:20px}a{color:#086a58}code{font-size:12px;overflow-wrap:anywhere}h1{font-size:36px}p{line-height:1.6}</style><h1>MedStock · Six agents</h1><p>This is your local agent directory. Open each agent by its name. Use <strong>@drpill in ASI:One</strong> for the inventory workflow. These links do not certify mailbox connectivity; ask “Which agents are available?” in MedStock for a live internal check.</p><main>''' + cards + '</main></html>'
    (ROOT / 'AGENT_LINKS.html').write_text(page, encoding='utf-8')
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Validate configuration without starting agents')
    options = parser.parse_args(argv)
    try:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        validate()
        if options.check:
            from uagents.crypto import Identity
            from config import coordinator_seed
            print(f'MedStock {VERSION}: configuration and port checks passed.')
            print('Coordinator identity:', Identity.from_seed(coordinator_seed(), 0).address)
            return 0
        with NetworkLock(ROOT):
            os.chdir(ROOT)
            from data_gen import main as make_database
            if not DB_PATH.exists():
                make_database()
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            bureau, runtime, agents = build_network(loop=loop)
            handler = configure_logging(agents)
            rows = write_agent_links(agents)
            print(f'\nMedStock {VERSION} — six agents, one window\n')
            print('Your inventory, seeds and profile are retained. Orders and payments are simulated.')
            print('Coordinator:', rows[0]['address'])
            print('All six agent links:', ROOT / 'AGENT_LINKS.html')
            print('Combined log:', ROOT / 'logs' / 'medstock.log')
            print('Keep this window open while using ASI:One. Press Ctrl+C once to stop.\n')
            try:
                bureau.run()
            finally:
                handler.flush()
                handler.close()
        return 0
    except KeyboardInterrupt:
        print('\nMedStock stopped.')
        return 0
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        print(f'\nMedStock could not start: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
