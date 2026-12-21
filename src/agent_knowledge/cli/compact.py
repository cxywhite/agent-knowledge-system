"""Fixed local read-only interface for small Agent responses."""
import argparse
from agent_knowledge.storage.safeio import KBError


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise KBError('invalid_arguments')


def parse(argv):
    cli = Parser(allow_abbrev=False, description='Local reference only. No actions or API calls.',
                 usage='%(prog)s {find QUERY,read ID REVISION,queue} [options]',
                 epilog='Use --if-known TAG only with the prior result in context. Default cap 8192 UTF-8 bytes.')
    commands = cli.add_subparsers(dest='command', required=True)
    for name in ('find', 'read', 'queue'):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument('--bytes', type=int, default=8192, help='response bytes, 256..65536')
        if name in ('find', 'read'):
            command.add_argument('--if-known', help='tag for the same query or exact read')
        if name == 'find':
            command.add_argument('query')
            command.add_argument('--limit', type=int, default=5, help='1..49')
            command.add_argument('--project')
            command.add_argument('--only-project', action='store_true')
            command.add_argument('--require', action='append', default=[], metavar='TERM',
                                 help='Require a contiguous Chinese phrase or a full ASCII token. Repeat for AND.')
        elif name == 'read':
            command.add_argument('id')
            command.add_argument('revision')
        elif name == 'queue':
            command.add_argument('--job', help='one original job ID')
    return cli.parse_args(argv)
