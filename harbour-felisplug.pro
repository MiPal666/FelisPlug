TARGET = harbour-felisplug
CONFIG += sailfishapp_no_deploy_qml sailfishapp c++11
SOURCES += src/main.cpp src/sessionsecrets.cpp
HEADERS += src/sessionsecrets.h
CONFIG += link_pkgconfig
PKGCONFIG += sailfishapp sailfishsecrets
INCLUDEPATH += /usr/include/Sailfish
QMAKE_LFLAGS += -Wl,--export-dynamic
!isEmpty(FELISPLUG_BUILD_VERSION): DEFINES += FELISPLUG_BUILD_VERSION=$$FELISPLUG_BUILD_VERSION

app_qml.files = qml/harbour-felisplug.qml icons/172x172/harbour-felisplug.png
app_qml.path = /usr/share/$${TARGET}/qml
app_pages.files = qml/pages/FirstPage.qml qml/pages/AboutPage.qml qml/pages/SecondPage.qml
app_pages.path = $$app_qml.path/pages
app_cover.files = qml/cover/CoverPage.qml
app_cover.path = $$app_qml.path/cover
app_python.files = qml/python/felisplug_backend.py qml/python/felisplug_store.py
app_python.path = $$app_qml.path/python
INSTALLS += app_qml app_pages app_cover app_python

TRANSLATIONS += translations/harbour-felisplug-cs.ts
SAILFISHAPP_ICONS = 86x86 108x108 128x128 172x172
DISTFILES += rpm/harbour-felisplug.spec harbour-felisplug.desktop \
    LICENSE docs/Apache-2.0.txt THIRD_PARTY.md README.md CHANGELOG.md \
    qml/harbour-felisplug.qml qml/pages/*.qml qml/cover/*.qml qml/python/*.py \
    translations/*.ts
