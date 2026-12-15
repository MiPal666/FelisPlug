// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef FELISPLUG_SESSIONSECRETS_H
#define FELISPLUG_SESSIONSECRETS_H

#include <QObject>
#include <QByteArray>
#include <Secrets/secretmanager.h>

// Private in-process bridge. All Sailfish Secrets requests run on the Qt
// thread; the Python worker waits for a bounded, asynchronous RPC result.
class SessionSecrets : public QObject
{
    Q_OBJECT
public:
    explicit SessionSecrets(QObject *parent = nullptr);
    ~SessionSecrets() override;

public slots:
    void shutdown();

private slots:
    void dispatch(qulonglong id, const QByteArray &request);

private:
    Sailfish::Secrets::SecretManager m_manager;
};

#endif
