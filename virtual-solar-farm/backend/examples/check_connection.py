"""Free protocol check: lists and calls MCP tools without a model request."""
import asyncio
import os

from agents.mcp import MCPServerStreamableHttp
from dotenv import load_dotenv


def connection():
    load_dotenv()
    role=os.getenv('VSF_ROLE','pe')
    if role not in {'pe','ops','mgr'}: raise ValueError('VSF_ROLE must be pe, ops or mgr')
    token=os.getenv('VSF_CLIENT_TOKEN')
    if not token: raise ValueError('Set VSF_CLIENT_TOKEN to this role token')
    base=os.getenv('VSF_BASE_URL','http://127.0.0.1:8001').rstrip('/')
    return role,dict(url=f'{base}/mcp/{role}/',headers={'Authorization':'Bearer '+token},timeout=30)


async def main():
    role,params=connection()
    async with MCPServerStreamableHttp(name='VSF '+role,params=params,client_session_timeout_seconds=30,
                                       cache_tools_list=True,use_structured_content=True) as server:
        tools=await server.list_tools()
        expected={'pe':27,'ops':24,'mgr':27}[role]
        assert len(tools)==expected,(len(tools),expected)
        result=await server.call_tool('get_plant_status',{'plant_id':'plant-a'})
        assert result.structuredContent['ok'],result.structuredContent
        print(f'Connected: {role}; {len(tools)} tools; '+result.structuredContent['summary'])


if __name__=='__main__': asyncio.run(main())
