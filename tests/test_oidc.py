"""Authlib authorization-code/PKCE and signed ID-token validation, offline transport."""
import json
import os
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit

import httpx2 as httpx
from joserfc import jwt
from joserfc.jwk import RSAKey
from starlette.requests import Request

from app.auth import oidc_client


class OIDCTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings=patch.dict(os.environ,OIDC_ISSUER='https://identity.example/tenant',OIDC_CLIENT_ID='resolveai-test',OIDC_CLIENT_SECRET='isolated-client-secret')
        self.settings.start();self.addCleanup(self.settings.stop)
        self.key=RSAKey.generate_key(2048,parameters={'kid':'test-key'})
        self.nonce=None;self.change={};self.token_requests=0
        self.client=oidc_client()
        self.client.client_kwargs['transport']=httpx.MockTransport(self.handle)

    def handle(self,request):
        if request.url.path.endswith('/.well-known/openid-configuration'):
            return httpx.Response(200,json={'issuer':os.environ['OIDC_ISSUER'],'authorization_endpoint':'https://identity.example/authorize','token_endpoint':'https://identity.example/token','jwks_uri':'https://identity.example/jwks','id_token_signing_alg_values_supported':['RS256']})
        if request.url.path=='/jwks':return httpx.Response(200,json={'keys':[self.key.as_dict(private=False)]})
        if request.url.path=='/token':
            self.token_requests+=1
            data=parse_qs(request.content.decode())
            self.assertIn('code_verifier',data,'PKCE verifier reaches the token exchange')
            claims=dict(iss=os.environ['OIDC_ISSUER'],sub='test-subject',aud='resolveai-test',iat=int(time.time()),exp=int(time.time())+600,nonce=self.nonce)
            claims.update(self.change)
            encoded=jwt.encode({'alg':'RS256','kid':'test-key'},claims,self.key)
            return httpx.Response(200,json={'access_token':'isolated-access-token','token_type':'Bearer','id_token':encoded})
        raise AssertionError('Unexpected external request: '+str(request.url))

    def request(self,session,query=''):
        return Request({'type':'http','http_version':'1.1','method':'GET','scheme':'https','path':'/auth/sso/callback',
            'query_string':query.encode(),'headers':[],'server':('resolveai.example',443),'client':('127.0.0.1',1),'session':session})

    async def flow(self):
        session={};request=self.request(session)
        redirect=await self.client.authorize_redirect(request,'https://resolveai.example/auth/sso/callback')
        values=parse_qs(urlsplit(redirect.headers['location']).query)
        self.assertEqual(values['code_challenge_method'],['S256']);self.assertIn('code_challenge',values)
        self.nonce=values['nonce'][0]
        return session,'code=test-code&state='+values['state'][0]

    async def test_authorization_code_pkce_nonce_signature_and_replay(self):
        session,query=await self.flow()
        result=await self.client.authorize_access_token(self.request(session,query),claims_options={'iss':{'essential':True,'value':os.environ['OIDC_ISSUER']}})
        self.assertEqual(result['userinfo']['sub'],'test-subject')
        with self.assertRaises(Exception):await self.client.authorize_access_token(self.request(session,query))
        self.assertEqual(self.token_requests,1,'Consumed state is never exchanged again')

    async def test_invalid_claims_and_unknown_state_are_rejected(self):
        for change in ({'iss':'https://other.example'},{'aud':'other-client'},{'exp':int(time.time())-600},{'nonce':'different'}):
            with self.subTest(change=change):
                self.change=change;session,query=await self.flow()
                with self.assertRaises(Exception):
                    await self.client.authorize_access_token(self.request(session,query),claims_options={'iss':{'essential':True,'value':os.environ['OIDC_ISSUER']}})
        count=self.token_requests
        with self.assertRaises(Exception):await self.client.authorize_access_token(self.request({},'code=test&state=unknown'))
        self.assertEqual(self.token_requests,count)


if __name__=='__main__':unittest.main()
