// Windows launcher for the ClippO browser edition. The release build embeds dist.
package main

import (
	"embed"
	"flag"
	"fmt"
	"io/fs"
	"net"
	"net/http"
	"os"
	"os/exec"
	"time"
)

//go:embed dist
var assets embed.FS

// The relay allows this exact browser origin, and IndexedDB is scoped to it.
const address = "127.0.0.1:1420"
const startURL = "http://" + address + "/"

func run(openBrowser bool) error {
	listener, err := net.Listen("tcp4", address)
	if err != nil {
		return fmt.Errorf("ClippO kann Port 1420 nicht öffnen. Prüfe, ob ClippO oder ein anderes Programm ihn bereits verwendet.\n%w", err)
	}
	defer listener.Close()
	dist, err := fs.Sub(assets, "dist")
	if err != nil {
		return err
	}
	files := http.FileServer(http.FS(dist))
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host != address {
			http.Error(w, "Unexpected host", http.StatusBadRequest)
			return
		}
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			w.Header().Set("Allow", "GET, HEAD")
			http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' https://vault.dashbohub.de; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
		files.ServeHTTP(w, r)
	})
	fmt.Printf("ClippO ist unter %s erreichbar. Zum Beenden dieses Fenster schließen.\n", startURL)
	if openBrowser {
		if err := exec.Command("rundll32.exe", "url.dll,FileProtocolHandler", startURL).Start(); err != nil {
			fmt.Fprintln(os.Stderr, "Bitte die Adresse im Browser öffnen.")
		}
	}
	server := http.Server{Handler: handler, ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 60 * time.Second}
	return server.Serve(listener)
}

func main() {
	noBrowser := flag.Bool("no-browser", false, "Serve ClippO without opening a browser tab")
	flag.Parse()
	if err := run(!*noBrowser); err != nil {
		fmt.Fprintln(os.Stderr, err)
		if !*noBrowser {
			fmt.Print("Zum Schließen die Eingabetaste drücken.")
			fmt.Scanln()
		}
		os.Exit(1)
	}
}
