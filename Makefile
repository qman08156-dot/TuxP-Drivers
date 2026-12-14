# Install the XP-Pen driver.  Packagers: make install DESTDIR=… PREFIX=/usr
PREFIX    ?= /usr
BINDIR    ?= $(PREFIX)/bin
DATADIR   ?= $(PREFIX)/share
UDEVDIR   ?= $(PREFIX)/lib/udev/rules.d
USERUNITS ?= $(PREFIX)/lib/systemd/user
AUTOSTART ?= /etc/xdg/autostart
APPDIR     = $(DATADIR)/xppen-bt

.PHONY: install uninstall test

install:
	install -d "$(DESTDIR)$(APPDIR)/xppen_bt/desktop" "$(DESTDIR)$(APPDIR)/xppen_bt/gui"
	install -m644 xppen_bt/*.py "$(DESTDIR)$(APPDIR)/xppen_bt/"
	install -m644 xppen_bt/desktop/*.py "$(DESTDIR)$(APPDIR)/xppen_bt/desktop/"
	install -m644 xppen_bt/gui/*.py "$(DESTDIR)$(APPDIR)/xppen_bt/gui/"
	install -m755 app.py driver.py session.py "$(DESTDIR)$(APPDIR)/"
	install -m644 popup.qml "$(DESTDIR)$(APPDIR)/"
	install -d "$(DESTDIR)$(BINDIR)"
	printf '#!/bin/sh\nexec python3 "%s/app.py" "$$@"\n' "$(APPDIR)" > "$(DESTDIR)$(BINDIR)/xppen-bt"
	printf '#!/bin/sh\nexec python3 "%s/session.py" "$$@"\n' "$(APPDIR)" > "$(DESTDIR)$(BINDIR)/xppen-bt-session"
	chmod 755 "$(DESTDIR)$(BINDIR)/xppen-bt" "$(DESTDIR)$(BINDIR)/xppen-bt-session"
	install -Dm644 packaging/70-xppen-bt.rules "$(DESTDIR)$(UDEVDIR)/70-xppen-bt.rules"
	install -Dm644 packaging/xppen-bt.desktop "$(DESTDIR)$(DATADIR)/applications/xppen-bt.desktop"
	install -Dm644 packaging/xppen-bt-session.desktop "$(DESTDIR)$(AUTOSTART)/xppen-bt-session.desktop"
	install -d "$(DESTDIR)$(USERUNITS)"
	sed "s|@BINDIR@|$(BINDIR)|" packaging/xppen-bt.service.in > "$(DESTDIR)$(USERUNITS)/xppen-bt.service"
	install -Dm644 README.md "$(DESTDIR)$(DATADIR)/doc/xppen-bt/README.md"
	install -Dm644 data/tuxp.png "$(DESTDIR)$(DATADIR)/icons/hicolor/512x512/apps/tuxp.png"
	install -Dm644 LICENSE "$(DESTDIR)$(DATADIR)/licenses/xppen-bt/LICENSE"

uninstall:
	rm -rf "$(DESTDIR)$(APPDIR)" "$(DESTDIR)$(DATADIR)/doc/xppen-bt"
	rm -f "$(DESTDIR)$(BINDIR)/xppen-bt" "$(DESTDIR)$(BINDIR)/xppen-bt-session" \
	      "$(DESTDIR)$(UDEVDIR)/70-xppen-bt.rules" "$(DESTDIR)$(DATADIR)/applications/xppen-bt.desktop" \
	      "$(DESTDIR)$(AUTOSTART)/xppen-bt-session.desktop" "$(DESTDIR)$(USERUNITS)/xppen-bt.service"

test:
	python3 -m unittest discover tests
