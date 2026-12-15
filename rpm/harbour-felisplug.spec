Name:       harbour-felisplug
Summary:    Unofficial EZVIZ smart plug controller
Version:    1.0.1
Release:    0.3
License:    GPL-3.0-or-later
URL:        https://github.com/MiPal666/FelisPlug
Source0:    %{name}-%{version}.tar.bz2
Requires:   sailfishsilica-qt5 >= 0.10.9
Requires:   python3-base
Requires:   python3-libs
Requires:   sailfishsecretsdaemon
Requires:   pyotherside-qml-plugin-python3-qt5
BuildRequires:  pkgconfig(sailfishapp) >= 1.0.3
BuildRequires:  pkgconfig(sailfishsecrets)
BuildRequires:  pkgconfig(Qt5Core)
BuildRequires:  pkgconfig(Qt5Qml)
BuildRequires:  pkgconfig(Qt5Quick)
BuildRequires:  desktop-file-utils
BuildRequires:  qt5-qttools-linguist

%description
Unofficial Sailfish OS client for controlling EZVIZ smart plugs.


%prep
%setup -q -n %{name}-%{version}

%build

%qmake5 FELISPLUG_BUILD_VERSION=%{version}-%{release}

%make_build


%install
%qmake5_install
# Keep the displayed version in sync even for incremental builds.
printf '%s\n' '%{version}-%{release}' > %{buildroot}%{_datadir}/%{name}/version
chmod 0644 %{buildroot}%{_datadir}/%{name}/version
translations_dir="%{buildroot}%{_datadir}/%{name}/translations"
install -d -m 0755 "$translations_dir"
for catalog in translations/%{name}-*.ts; do
    filename=${catalog##*/}
    lrelease -nounfinished "$catalog" -qm "$translations_dir/${filename%.ts}.qm"
done


desktop-file-install --delete-original  --dir %{buildroot}%{_datadir}/applications  %{buildroot}%{_datadir}/applications/*.desktop

%files
%license LICENSE docs/Apache-2.0.txt THIRD_PARTY.md
%doc README.md CHANGELOG.md
%{_bindir}/%{name}
%{_datadir}/%{name}
%{_datadir}/applications/%{name}.desktop
%{_datadir}/icons/hicolor/*/apps/%{name}.png
