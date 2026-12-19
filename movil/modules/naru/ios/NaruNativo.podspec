Pod::Spec.new do |s|
  s.name = 'NaruNativo'
  s.version = '0.1.0'
  s.summary = 'Naru para iPhone'
  s.description = s.summary
  s.license = 'Proprietary'
  s.author = 'Naru'
  s.homepage = 'https://github.com/nicorosaless/lasecre'
  s.source = { :git => s.homepage + '.git' }
  s.platform = :ios, '18.0'
  s.swift_version = '5.9'
  s.static_framework = true
  s.dependency 'ExpoModulesCore'
  s.source_files = '*.swift'
  s.pod_target_xcconfig = { 'DEFINES_MODULE' => 'YES', 'SWIFT_ACTIVE_COMPILATION_CONDITIONS' => '$(inherited) NARU' }
end
