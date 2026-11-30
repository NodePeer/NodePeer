#!/usr/bin/env python3
"""Test that -whitelist is not applied to inbound peers on an onion bind
(CVE-2025-62860)."""

from test_framework.p2p import P2PInterface
from test_framework.test_framework import BitcoinTestFramework
from test_framework.util import assert_equal, p2p_port


class WhitelistOnionTest(BitcoinTestFramework):
    def set_test_params(self):
        self.num_nodes = 1
        # Use a spare p2p port for the onion bind.
        self.onion_port = p2p_port(self.num_nodes)
        self.extra_args = [[
            "-whitelist=noban@127.0.0.1",
            f"-bind=127.0.0.1:{self.onion_port}=onion",
        ]]

    def run_test(self):
        node = self.nodes[0]

        self.log.info("Normal inbound from a whitelisted IP gets the permission")
        node.add_p2p_connection(P2PInterface())
        peer = node.getpeerinfo()[-1]
        assert_equal(peer["permissions"], ["noban"])

        self.log.info("Inbound on the onion bind from the same IP gets none")
        node.add_p2p_connection(P2PInterface(), dstport=self.onion_port)
        peer = node.getpeerinfo()[-1]
        assert_equal(peer["network"], "onion")
        assert_equal(peer["permissions"], [])


if __name__ == '__main__':
    WhitelistOnionTest().main()
