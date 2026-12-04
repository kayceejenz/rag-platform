import { NextResponse } from 'next/server';
import { getAuthUser } from '@/lib/api/auth';
import { backendFetch } from '@/lib/api/backend';
import { apiError, proxyResponse } from '@/lib/api/proxy-response';

type Params = { params: Promise<{ conversationId: string }> };

async function forward(
	request: Request | null,
	params: Params['params'],
	method: 'GET' | 'POST',
) {
	const user = await getAuthUser();
	if (!user)
		return NextResponse.json(
			{ error: 'Unauthorized' },
			{ status: 401 },
		);
	try {
		const { conversationId } = await params;
		const query = new URLSearchParams();
		if (method === 'GET' && request) {
			const supplied = new URL(request.url).searchParams;
			for (const key of ['limit', 'offset']) {
				const value = supplied.get(key);
				if (value !== null) query.set(key, value);
			}
		}
		return proxyResponse(
			await backendFetch(
				user.accessToken,
				`/conversations/${conversationId}/messages?${query}`,
				{
					method,
					headers:
						method === 'POST'
							? {
									'content-type':
										'application/json',
								}
							: undefined,
					body: request && method === 'POST'
						? JSON.stringify(
								await request.json(),
							)
						: undefined,
				},
			),
		);
	} catch (error) {
		return apiError(error);
	}
}

export async function GET(request: Request, { params }: Params) {
	return forward(request, params, 'GET');
}

export async function POST(request: Request, { params }: Params) {
	return forward(request, params, 'POST');
}
