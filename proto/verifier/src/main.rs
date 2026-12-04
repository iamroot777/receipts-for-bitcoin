// verifier: checks one transaction input with Bitcoin Core's own script
// interpreter (libbitcoinconsensus, vendored from Bitcoin Core v26.0 by the
// `bitcoinconsensus` crate).
//
// Reads lines from stdin:   <spent scriptPubKey hex> <spent amount in sats> <spending tx hex> <input index>
// Writes one line per input: OK   or   FAIL <code>
//
// Flags used: P2SH, DERSIG, NULLDUMMY, CHECKLOCKTIMEVERIFY, CHECKSEQUENCEVERIFY, WITNESS
// (every consensus script rule that applies to a segwit v0 spend).
//
// What this does NOT check: anything that needs the chain itself, such as
// whether the spent coin exists, double spends, fees, or the BIP68 rule that a
// relative wait has really passed. The demo checks those by the published rules.

use std::io::{self, BufRead};

fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).expect("bad hex"))
        .collect()
}

fn main() {
    eprintln!("libbitcoinconsensus API version {}", bitcoinconsensus::version());
    for line in io::stdin().lock().lines() {
        let line = line.expect("stdin");
        let p: Vec<&str> = line.split_whitespace().collect();
        if p.len() != 4 {
            continue;
        }
        let spk = unhex(p[0]);
        let amount: u64 = p[1].parse().expect("amount");
        let tx = unhex(p[2]);
        let idx: usize = p[3].parse().expect("index");
        match bitcoinconsensus::verify(&spk, amount, &tx, None, idx) {
            Ok(()) => println!("OK"),
            Err(e) => println!("FAIL {:?}", e),
        }
    }
}
