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
	"syscall"
	"time"
	"unsafe"
)

//go:embed dist
var assets embed.FS

// The relay allows this exact browser origin, and IndexedDB is scoped to it.
const address = "127.0.0.1:1420"
const startURL = "http://" + address + "/"

// Each open page keeps a streaming request alive, including in background tabs.
// Allow time for the browser to start, and for a reload to reconnect.
func stopAfterLastTab(server *http.Server, tabs <-chan int) {
	active := 0
	deadline := time.After(2 * time.Minute)
	for {
		select {
		case delta := <-tabs:
			active += delta
			deadline = nil
			if active == 0 {
				deadline = time.After(8 * time.Second)
			}
		case <-deadline:
			server.Close()
			return
		}
	}
}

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
	tabs := make(chan int)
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
		if r.URL.Path == "/browser-session" {
			if r.Method != http.MethodGet || r.Header.Get("Sec-Fetch-Site") != "same-origin" {
				http.Error(w, "Same-origin page required", http.StatusForbidden)
				return
			}
			tabs <- 1
			defer func() { tabs <- -1 }()
			w.Header().Set("Content-Type", "text/event-stream")
			fmt.Fprint(w, ": connected\n\n")
			w.(http.Flusher).Flush()
			<-r.Context().Done()
			return
		}
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' https://vault.dashbohub.de; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
		files.ServeHTTP(w, r)
	})
	fmt.Printf("ClippO ist unter %s erreichbar.\n", startURL)
	if openBrowser {
		if err := exec.Command("rundll32.exe", "url.dll,FileProtocolHandler", startURL).Start(); err != nil {
			return fmt.Errorf("Bitte ClippO erneut starten. Der Standardbrowser konnte nicht geöffnet werden: %w", err)
		}
	}
	server := http.Server{Handler: handler, ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 60 * time.Second}
	go stopAfterLastTab(&server, tabs)
	if err := server.Serve(listener); err != http.ErrServerClosed {
		return err
	}
	return nil
}

func main() {
	noBrowser := flag.Bool("no-browser", false, "Serve ClippO without opening a browser tab")
	flag.Parse()
	if err := run(!*noBrowser); err != nil {
		fmt.Fprintln(os.Stderr, err)
		if !*noBrowser {
			title, _ := syscall.UTF16PtrFromString("ClippO")
			message, _ := syscall.UTF16PtrFromString(err.Error())
			syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(
				0, uintptr(unsafe.Pointer(message)), uintptr(unsafe.Pointer(title)), 0x10)
		}
		os.Exit(1)
	}
}
