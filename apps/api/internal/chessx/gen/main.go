// Command gen precomputes the position hash of every named opening, so the
// server does not replay 3,800 move lists at startup.
//
// Run with: go generate ./internal/chessx
package main

import (
	"bufio"
	"fmt"
	"os"
	"strings"

	"github.com/kwyj1bo/skewer/apps/api/internal/chessx"
)

func main() {
	in, err := os.Open("openings/openings.tsv")
	if err != nil {
		panic(err)
	}
	defer in.Close()
	out, err := os.Create("openings/openings_hashed.tsv")
	if err != nil {
		panic(err)
	}
	defer out.Close()
	w := bufio.NewWriter(out)
	defer w.Flush()
	sc := bufio.NewScanner(in)
	sc.Scan() // header
	n := 0
	for sc.Scan() {
		cols := strings.Split(sc.Text(), "\t")
		if len(cols) != 3 {
			continue
		}
		var sans []string
		for _, tok := range strings.Fields(cols[2]) {
			if !strings.HasSuffix(tok, ".") {
				sans = append(sans, tok)
			}
		}
		plies, err := chessx.ReplaySAN(sans)
		if err != nil || len(plies) == 0 {
			fmt.Fprintln(os.Stderr, "skip:", cols[1], err)
			continue
		}
		fmt.Fprintf(w, "%d\t%s\t%s\n", plies[len(plies)-1].HashAfter, cols[0], cols[1])
		n++
	}
	fmt.Fprintln(os.Stderr, "wrote", n, "openings")
}
