# HELIOS Static Frontend Hosting (Demo Mode)

This guide builds the static `VITE_DEMO_MODE=1` bundle (using `frontend/public/demo-data/*.json`, Day-1 2023 TRAIN data only) and hosts it on Amazon S3 + CloudFront with zero backend servers.

> **Do not deploy 2024 data.** `scripts/export_demo_data.py` exports only the Day-1 2023 CME replay.

## 1. Build Static Bundle (Windows PowerShell)

```powershell
cd frontend
$env:VITE_DEMO_MODE = "1"
npm ci
npm run build
```

This produces `frontend/dist/` containing `index.html`, compiled assets, and `demo-data/*.json`.

## 2. Upload to S3 & Invalidate CloudFront

```powershell
aws s3 sync frontend/dist/ s3://<YOUR_FRONTEND_BUCKET>/ --delete
aws cloudfront create-invalidation --distribution-id <YOUR_DISTRIBUTION_ID> --paths "/*"
```

## 3. Optional SAM / CloudFormation Snippet (Commented, Do Not Deploy Automatically)

```yaml
# AWSTemplateFormatVersion: '2010-09-09'
# Description: Optional static hosting for HELIOS VITE_DEMO_MODE=1 frontend
# Resources:
#   HeliosFrontendBucket:
#     Type: AWS::S3::Bucket
#     Properties:
#       PublicAccessBlockConfiguration:
#         BlockPublicAcls: true
#         BlockPublicPolicy: true
#         IgnorePublicAcls: true
#         RestrictPublicBuckets: true
#
#   HeliosOriginAccessControl:
#     Type: AWS::CloudFront::OriginAccessControl
#     Properties:
#       OriginAccessControlConfig:
#         Name: helios-frontend-oac
#         OriginAccessControlOriginType: s3
#         SigningBehavior: always
#         SigningProtocol: sigv4
#
#   HeliosDistribution:
#     Type: AWS::CloudFront::Distribution
#     Properties:
#       DistributionConfig:
#         Enabled: true
#         DefaultRootObject: index.html
#         Origins:
#           - Id: S3Origin
#             DomainName: !GetAtt HeliosFrontendBucket.RegionalDomainName
#             S3OriginConfig:
#               OriginAccessIdentity: ""
#             OriginAccessControlId: !GetAtt HeliosOriginAccessControl.Id
#         DefaultCacheBehavior:
#           TargetOriginId: S3Origin
#           ViewerProtocolPolicy: redirect-to-https
#           AllowedMethods: [GET, HEAD]
#           CachedMethods: [GET, HEAD]
#           ForwardedValues:
#             QueryString: false
#         CustomErrorResponses:
#           - ErrorCode: 403
#             ResponseCode: 200
#             ResponsePagePath: /index.html
#           - ErrorCode: 404
#             ResponseCode: 200
#             ResponsePagePath: /index.html
```
