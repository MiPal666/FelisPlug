import QtQuick 2.0
import Sailfish.Silica 1.0
import io.thp.pyotherside 1.5

Page {
    id: page

    property var appWindowRef

    allowedOrientations: Orientation.All

    property string viewState: "loading"
    property bool busy: true
    property string errorText: ""

    function updateCoverCounts(onCount, offCount, unavailableCount, totalCount) {
        if (!appWindowRef)
            return

        appWindowRef.coverOnCount = onCount
        appWindowRef.coverOffCount = offCount
        appWindowRef.coverUnavailableCount = unavailableCount
        appWindowRef.coverPlugCount = totalCount
    }

    function replacePlugs(plugs) {
        var onCount = 0
        var offCount = 0
        var unavailableCount = 0

        plugModel.clear()
        if (!plugs) {
            updateCoverCounts(0, 0, 0, 0)
            return
        }

        for (var i = 0; i < plugs.length; ++i) {
            var isOn = plugs[i].is_on === true
            var isAvailable = plugs[i].online !== false
                    && (plugs[i].is_on === true || plugs[i].is_on === false)

            if (!isAvailable)
                unavailableCount += 1
            else if (isOn)
                onCount += 1
            else
                offCount += 1

            plugModel.append({
                "plugName": plugs[i].name,
                "serial": plugs[i].serial,
                "isOn": isOn,
                "isAvailable": isAvailable,
                "groupId": plugs[i].group_id === undefined ? null : plugs[i].group_id
            })
        }

        updateCoverCounts(onCount, offCount, unavailableCount, plugs.length)
    }


    function invalidatePlugs() {
        for (var i = 0; i < plugModel.count; ++i)
            plugModel.setProperty(i, "isAvailable", false)
        updateCoverCounts(0, 0, plugModel.count, plugModel.count)
    }

    function formatBackendError(result) {
        var code = parseInt(result.error_code)
        var hasCode = !isNaN(code)
        if (code === 1226 || code === 1013 || code === 1014)
            return qsTr("Incorrect account or password.")
        if (code === 1011 || code === 1012)
            return qsTr("Incorrect verification code.")
        if (code === 1015)
            return qsTr("EZVIZ account is locked.")
        if (result.error_kind === "device_unavailable" || code === 2003 || code === 2009) {
            var name = result.device_name || result.serial || qsTr("Device")
            if (hasCode)
                return qsTr('Device "%1" is unavailable. Reconnect it and refresh the list. (EZVIZ %2)').arg(name).arg(code)
            return qsTr('Device "%1" is unavailable. Reconnect it and refresh the list.').arg(name)
        }
        if (hasCode)
            return qsTr("EZVIZ service error (code %1).").arg(code)
        if (result.error === "Verification expired. Sign in again.")
            return qsTr("Verification expired. Sign in again.")
        if (result.error === "Signed out locally. EZVIZ server logout could not be confirmed.")
            return qsTr("Signed out locally. EZVIZ server logout could not be confirmed.")
        if (result.error === "Local logout could not be saved. Retry logout.")
            return qsTr("Local logout could not be saved. Retry logout.")
        if (result.error === "Authentication failed. Sign in again.")
            return qsTr("Authentication failed. Sign in again.")
        if (result.error === "Secure session storage unavailable. Restart or retry.")
            return qsTr("Secure session storage unavailable. Restart or retry.")
        if (result.error === "Signed out locally. Secure storage cleanup is pending.")
            return qsTr("Signed out locally. Secure storage cleanup is pending.")
        if (result.error === "Signed out locally. Server logout unconfirmed; secure storage cleanup pending.")
            return qsTr("Signed out locally. Server logout unconfirmed; secure storage cleanup pending.")
        if (result.error === "Session expired. Secure storage cleanup is pending.")
            return qsTr("Session expired. Secure storage cleanup is pending.")
        if (result.error === "Session expired")
            return qsTr("Session expired")
        if (result.error === "Login required")
            return qsTr("Login required")
        if (result.error === "Signed in. Device list unavailable; refresh to retry.")
            return qsTr("Signed in. Device list unavailable; refresh to retry.")
        return result.error || qsTr("Unknown error")
    }

    function applyResult(result) {
        busy = false

        if (!result) {
            errorText = qsTr("Empty response from backend")
            if (viewState === "plugs")
                invalidatePlugs()
            return
        }

        if (result.account !== undefined && result.account !== "")
            accountField.text = result.account

        if (result.plugs !== undefined)
            replacePlugs(result.plugs)

        if (result.status === "ok") {
            errorText = result.error ? formatBackendError(result) : ""
            accountField.focus = false
            passwordField.focus = false
            mfaField.focus = false
            Qt.inputMethod.hide()
            passwordField.text = ""
            mfaField.text = ""
            viewState = "plugs"
        } else if (result.status === "mfa_required") {
            errorText = result.message || qsTr("Verification code sent")
            passwordField.text = ""
            viewState = "mfa"
        } else if (result.status === "login_required") {
            errorText = result.error ? formatBackendError(result) : ""
            passwordField.text = ""
            mfaField.text = ""
            replacePlugs([])
            viewState = "login"
        } else {
            errorText = formatBackendError(result)
            if (viewState === "plugs" && result.plugs === undefined)
                invalidatePlugs()
            if (viewState === "loading")
                viewState = "login"
        }
    }

    // Shared entry point for both the Cover action and foreground activation.
    function refreshPlugs() {
        if (viewState !== "plugs" || busy)
            return
        backendCall("felisplug_backend.refresh", [])
    }

    Connections {
        target: appWindowRef
        onRefreshRequested: page.refreshPlugs()
    }

    function backendCall(name, args) {
        if (busy && name !== "felisplug_backend.initialize")
            return
        busy = true
        python.call(name, args || [], function(result) {
            applyResult(result)
        })
    }

    ListModel {
        id: plugModel
    }

    Python {
        id: python

        Component.onCompleted: {
            addImportPath(Qt.resolvedUrl("../python"))
            importModule("felisplug_backend", function() {
                page.backendCall("felisplug_backend.initialize", [])
            })
        }

        onError: {
            busy = false
            errorText = qsTr("Backend operation failed. Please try again.")
            passwordField.text = ""
            mfaField.text = ""
            if (viewState === "plugs")
                invalidatePlugs()
            if (viewState === "loading")
                viewState = "login"
        }
    }

    SilicaFlickable {
        id: loginView
        anchors.fill: parent
        visible: viewState === "login" || viewState === "mfa"
        contentHeight: loginColumn.height + Theme.paddingLarge

        VerticalScrollDecorator {}

        Column {
            id: loginColumn
            width: parent.width
            spacing: Theme.paddingMedium

            PageHeader {
                title: qsTr("Felis Plug for EZVIZ")
            }

            Label {
                width: parent.width - 2 * Theme.horizontalPageMargin
                x: Theme.horizontalPageMargin
                wrapMode: Text.Wrap
                color: Theme.secondaryColor
                text: viewState === "mfa"
                      ? qsTr("Enter the verification code sent by EZVIZ.")
                      : qsTr("Sign in to your EZVIZ account.")
            }

            TextField {
                id: accountField
                width: parent.width
                visible: viewState === "login"
                enabled: !busy
                label: qsTr("Email or account")
                placeholderText: qsTr("Email or account")
                inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText
            }

            TextField {
                id: passwordField
                width: parent.width
                visible: viewState === "login"
                enabled: !busy
                label: qsTr("Password")
                placeholderText: qsTr("Password")
                echoMode: TextInput.Password
                inputMethodHints: Qt.ImhNoPredictiveText
                EnterKey.enabled: !busy && text.length > 0 && accountField.text.length > 0
                EnterKey.iconSource: "image://theme/icon-m-enter-accept"
                EnterKey.onClicked: signInButton.clicked()
            }

            Button {
                id: signInButton
                anchors.horizontalCenter: parent.horizontalCenter
                visible: viewState === "login"
                enabled: !busy && accountField.text.length > 0 && passwordField.text.length > 0
                text: qsTr("Sign in")
                onClicked: {
                    if (busy || !accountField.text.length || !passwordField.text.length)
                        return
                    page.backendCall("felisplug_backend.login",
                                     [accountField.text, passwordField.text])
                    passwordField.text = ""
                }
            }

            TextField {
                id: mfaField
                width: parent.width
                visible: viewState === "mfa"
                enabled: !busy
                label: qsTr("Verification code")
                placeholderText: qsTr("Verification code")
                inputMethodHints: Qt.ImhDigitsOnly
                EnterKey.enabled: !busy && text.length > 0
                EnterKey.iconSource: "image://theme/icon-m-enter-accept"
                EnterKey.onClicked: verifyButton.clicked()
            }

            Button {
                id: verifyButton
                anchors.horizontalCenter: parent.horizontalCenter
                visible: viewState === "mfa"
                enabled: !busy && mfaField.text.length > 0
                text: qsTr("Verify")
                onClicked: {
                    if (busy || !mfaField.text.length)
                        return
                    page.backendCall("felisplug_backend.submit_mfa", [mfaField.text])
                    mfaField.text = ""
                }
            }

            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: viewState === "mfa"
                enabled: !busy
                text: qsTr("Back to sign in")
                onClicked: page.backendCall("felisplug_backend.cancel_mfa", [])
            }

            Label {
                width: parent.width - 2 * Theme.horizontalPageMargin
                x: Theme.horizontalPageMargin
                visible: errorText.length > 0
                wrapMode: Text.Wrap
                color: Theme.highlightColor
                text: errorText
            }

            Label {
                width: parent.width - 2 * Theme.horizontalPageMargin
                x: Theme.horizontalPageMargin
                visible: viewState === "login"
                wrapMode: Text.Wrap
                color: Theme.secondaryColor
                font.pixelSize: Theme.fontSizeSmall
                text: qsTr("Your password is used only for authentication and is not stored. EZVIZ session tokens are protected by Sailfish Secrets.")
            }
        }
    }

    SilicaListView {
        id: listView
        anchors.fill: parent
        visible: viewState === "plugs"
        model: plugModel

        PullDownMenu {
            MenuItem {
                text: qsTr("About")
                onClicked: pageStack.push(Qt.resolvedUrl("AboutPage.qml"))
            }
            MenuItem {
                text: qsTr("Logout")
                enabled: !busy
                onClicked: page.backendCall("felisplug_backend.logout", [])
            }
            MenuItem {
                text: qsTr("Refresh")
                enabled: !busy
                onClicked: page.backendCall("felisplug_backend.refresh", [])
            }
        }

        header: Column {
            width: listView.width

            PageHeader {
                title: qsTr("Felis Plug for EZVIZ")
            }

            Label {
                width: parent.width - 2 * Theme.horizontalPageMargin
                x: Theme.horizontalPageMargin
                visible: errorText.length > 0
                wrapMode: Text.Wrap
                color: Theme.highlightColor
                text: errorText
            }
        }

        delegate: BackgroundItem {
            id: plugItem
            width: listView.width
            height: Theme.itemSizeMedium

            Column {
                anchors {
                    left: parent.left
                    leftMargin: Theme.horizontalPageMargin
                    right: powerSwitch.left
                    rightMargin: Theme.paddingMedium
                    verticalCenter: parent.verticalCenter
                }
                spacing: 0

                Label {
                    width: parent.width
                    text: plugName
                    truncationMode: TruncationMode.Fade
                    color: isAvailable
                           ? (plugItem.highlighted ? Theme.highlightColor : Theme.primaryColor)
                           : Theme.secondaryColor
                }

                Label {
                    width: parent.width
                    visible: !isAvailable
                    text: qsTr("Unavailable")
                    color: Theme.highlightColor
                    font.pixelSize: Theme.fontSizeSmall
                }
            }

            Switch {
                id: powerSwitch
                anchors {
                    right: parent.right
                    rightMargin: Theme.horizontalPageMargin
                    verticalCenter: parent.verticalCenter
                }
                checked: isOn
                enabled: !busy && isAvailable
                opacity: isAvailable ? 1.0 : 0.30

                onClicked: {
                    var requested = checked
                    // Display the last confirmed state until the backend returns.
                    checked = Qt.binding(function() { return isOn })
                    page.backendCall("felisplug_backend.set_plug",
                                     [serial, requested, plugName])
                }
            }
        }


        ViewPlaceholder {
            enabled: !busy && plugModel.count === 0
            text: qsTr("No EZVIZ smart plugs found")
            hintText: qsTr("Pull down to refresh")
        }
    }

    BusyIndicator {
        anchors.centerIn: parent
        running: busy
        size: BusyIndicatorSize.Large
    }
}
