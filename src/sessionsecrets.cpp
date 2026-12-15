// SPDX-License-Identifier: GPL-3.0-or-later
#include "sessionsecrets.h"

#include <QElapsedTimer>
#include <QHash>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMetaObject>
#include <QMutex>
#include <QMutexLocker>
#include <QSharedPointer>
#include <QThread>
#include <QUuid>
#include <QWaitCondition>
#include <Secrets/deletesecretrequest.h>
#include <Secrets/secret.h>
#include <Secrets/storedsecretrequest.h>
#include <Secrets/storesecretrequest.h>
#include <cstring>
#include <cstddef>

using namespace Sailfish::Secrets;

namespace {
constexpr int MaxSecretBytes = 32 * 1024;
constexpr int MaxRpcBytes = 64 * 1024;
constexpr int RpcTimeoutMs = 120000;

struct RpcState {
    QWaitCondition readyCondition;
    QByteArray response;
    bool ready = false;
};

QMutex rpcMutex;
QHash<qulonglong, QSharedPointer<RpcState>> pending;
SessionSecrets *bridge = nullptr;
qulonglong nextId = 0;

QByteArray reply(const char *status, const QByteArray &data = QByteArray())
{
    QJsonObject obj;
    obj.insert(QStringLiteral("status"), QString::fromLatin1(status));
    if (!data.isEmpty())
        obj.insert(QStringLiteral("data"), QString::fromLatin1(data.toBase64()));
    return QJsonDocument(obj).toJson(QJsonDocument::Compact);
}

void complete(qulonglong id, const QByteArray &response)
{
    QMutexLocker lock(&rpcMutex);
    const auto state = pending.value(id);
    if (!state.isNull() && !state->ready) {
        state->response = response;
        state->ready = true;
        state->readyCondition.wakeOne();
    }
}

bool isPending(qulonglong id)
{
    QMutexLocker lock(&rpcMutex);
    const auto state = pending.value(id);
    return !state.isNull() && !state->ready;
}

bool validId(const QString &id)
{
    const QUuid uuid(id);
    return !uuid.isNull() && uuid.toString().mid(1, 36) == id;
}

Secret::Identifier identifier(const QString &id)
{
    return Secret::Identifier(QStringLiteral("FelisPlug/session-") + id, QString(),
                              QStringLiteral("org.sailfishos.secrets.plugin.storage.sqlite"));
}
} // namespace

SessionSecrets::SessionSecrets(QObject *parent) : QObject(parent)
{
    QMutexLocker lock(&rpcMutex);
    bridge = this;
}

SessionSecrets::~SessionSecrets()
{
    shutdown();
}

void SessionSecrets::shutdown()
{
    QMutexLocker lock(&rpcMutex);
    if (bridge == this)
        bridge = nullptr;
    for (const auto &state : pending) {
        state->response = reply("error");
        state->ready = true;
        state->readyCondition.wakeOne();
    }
}

void SessionSecrets::dispatch(qulonglong id, const QByteArray &request)
{
    if (!isPending(id))
        return;
    QJsonParseError error;
    const auto document = QJsonDocument::fromJson(request, &error);
    const auto obj = document.object();
    const QString op = obj.value(QStringLiteral("op")).toString();
    const QString key = obj.value(QStringLiteral("id")).toString();
    if (error.error != QJsonParseError::NoError || !document.isObject() || !validId(key)) {
        complete(id, reply("error"));
        return;
    }

    if (op == QStringLiteral("read")) {
        auto *r = new StoredSecretRequest(this);
        r->setManager(&m_manager);
        r->setIdentifier(identifier(key));
        r->setUserInteractionMode(SecretManager::SystemInteraction);
        connect(r, &Request::statusChanged, this, [r, id]() {
            if (r->status() != Request::Finished)
                return;
            if (r->result().code() == Result::Succeeded) {
                const QByteArray data = r->secret().data();
                complete(id, !data.isEmpty() && data.size() <= MaxSecretBytes
                         ? reply("ok", data) : reply("error"));
            } else {
                complete(id, reply(r->result().errorCode() == Result::InvalidSecretError
                                   ? "missing" : "error"));
            }
            r->deleteLater();
        });
        r->startRequest();
    } else if (op == QStringLiteral("store")) {
        const QByteArray encoded = obj.value(QStringLiteral("data")).toString().toLatin1();
        const QByteArray data = QByteArray::fromBase64(encoded);
        if (data.isEmpty() || data.size() > MaxSecretBytes || data.toBase64() != encoded) {
            complete(id, reply("error"));
            return;
        }
        auto *r = new StoreSecretRequest(this);
        r->setManager(&m_manager);
        Secret secret(identifier(key));
        secret.setType(Secret::TypeBlob);
        secret.setData(data);
        r->setSecretStorageType(StoreSecretRequest::StandaloneDeviceLockSecret);
        r->setDeviceLockUnlockSemantic(SecretManager::DeviceLockKeepUnlocked);
        r->setAccessControlMode(SecretManager::OwnerOnlyMode);
        r->setEncryptionPluginName(QStringLiteral("org.sailfishos.secrets.plugin.encryption.openssl"));
        r->setUserInteractionMode(SecretManager::SystemInteraction);
        r->setSecret(secret);
        connect(r, &Request::statusChanged, this, [r, id]() {
            if (r->status() != Request::Finished)
                return;
            complete(id, reply(r->result().code() == Result::Succeeded ? "ok" : "error"));
            r->deleteLater();
        });
        r->startRequest();
    } else if (op == QStringLiteral("delete")) {
        auto *r = new DeleteSecretRequest(this);
        r->setManager(&m_manager);
        r->setIdentifier(identifier(key));
        r->setUserInteractionMode(SecretManager::SystemInteraction);
        connect(r, &Request::statusChanged, this, [r, id]() {
            if (r->status() != Request::Finished)
                return;
            const bool ok = r->result().code() == Result::Succeeded ||
                    r->result().errorCode() == Result::InvalidSecretError;
            complete(id, reply(ok ? "ok" : "error"));
            r->deleteLater();
        });
        r->startRequest();
    } else {
        complete(id, reply("error"));
    }
}

// Resolved by ctypes.CDLL(None), not an external CLI or D-Bus service.
// The PyOtherSide worker must call this with the Python GIL released.
extern "C" Q_DECL_EXPORT int felisplug_secrets_rpc(const char *input, std::size_t length,
                                                   char *output, std::size_t capacity)
{
    if (!input || !output || !length || length > MaxRpcBytes || capacity < MaxRpcBytes)
        return -1;

    QMutexLocker lock(&rpcMutex);
    if (!bridge || QThread::currentThread() == bridge->thread() || !pending.isEmpty())
        return -1;
    const qulonglong id = ++nextId;
    const auto state = QSharedPointer<RpcState>::create();
    pending.insert(id, state);
    const QByteArray request(input, static_cast<int>(length));
    if (!QMetaObject::invokeMethod(bridge, "dispatch", Qt::QueuedConnection,
                                   Q_ARG(qulonglong, id), Q_ARG(QByteArray, request))) {
        pending.remove(id);
        return -1;
    }

    QElapsedTimer timer;
    timer.start();
    while (!state->ready) {
        const qint64 remaining = RpcTimeoutMs - timer.elapsed();
        if (remaining <= 0)
            break;
        state->readyCondition.wait(&rpcMutex, static_cast<unsigned long>(remaining));
    }
    pending.remove(id);
    // Do not race a late, uncertain native operation with a new transaction.
    // The persistent pending-ID journal is recovered on the next launch.
    if (!state->ready)
        bridge = nullptr;
    if (!state->ready || state->response.isEmpty() ||
            static_cast<std::size_t>(state->response.size()) > capacity)
        return -1;
    std::memcpy(output, state->response.constData(), state->response.size());
    return state->response.size();
}
