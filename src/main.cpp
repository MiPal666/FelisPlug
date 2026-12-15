// SPDX-FileCopyrightText: 2026 Michal Kasík (MiPal)
// SPDX-License-Identifier: GPL-3.0-or-later

#include <sailfishapp.h>
#include "sessionsecrets.h"
#include <QCoreApplication>
#include <QFile>
#include <QGuiApplication>
#include <QLocale>
#include <QQuickView>
#include <QScopedPointer>
#include <QTranslator>
#include <QUrl>

#define FELISPLUG_STRINGIFY_IMPL(value) #value
#define FELISPLUG_STRINGIFY(value) FELISPLUG_STRINGIFY_IMPL(value)

int main(int argc, char *argv[])
{
    QScopedPointer<QGuiApplication> app(SailfishApp::application(argc, argv));
    app->setOrganizationName(QStringLiteral("cz.feliscatus"));
    app->setApplicationName(QStringLiteral("felisplug"));
#ifdef FELISPLUG_BUILD_VERSION
    app->setApplicationVersion(QString::fromLatin1(FELISPLUG_STRINGIFY(FELISPLUG_BUILD_VERSION)));
#endif
    // RPM metadata is authoritative even when qmake reuses object files.
    QFile versionFile(SailfishApp::pathTo(QStringLiteral("version")).toLocalFile());
    if (versionFile.open(QIODevice::ReadOnly)) {
        const QByteArray version = versionFile.read(128).trimmed();
        if (!version.isEmpty() && versionFile.atEnd())
            app->setApplicationVersion(QString::fromLatin1(version));
    }

    QTranslator translator;
    if (translator.load(QLocale::system(), QStringLiteral("harbour-felisplug"),
                        QStringLiteral("-"), SailfishApp::pathTo(QStringLiteral("translations")).toLocalFile()))
        app->installTranslator(&translator);

    SessionSecrets secrets;
    QObject::connect(app.data(), &QCoreApplication::aboutToQuit,
                     &secrets, &SessionSecrets::shutdown);

    QScopedPointer<QQuickView> view(SailfishApp::createView());
    view->setSource(SailfishApp::pathTo(QStringLiteral("qml/harbour-felisplug.qml")));
    if (view->status() == QQuickView::Error)
        return 1;
    view->show();
    return app->exec();
}
