#include<bits/stdc++.h>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define max(a,b) ((a)>(b))?(a):(b)
#define min(a,b) ((a)<(b))?(a):(b)
#define N 100005
using namespace std;
ll cnt;
ll board[6][6],cnt1,cnt2;
ll check()
{
	for(int i=1;i<=5;i++)
	{
		if(board[i][1]==board[i][4]&&board[i][2]==board[i][4]&&board[i][3]==board[i][4]&&board[i][4]==board[i][5])return 0;
		if(board[1][i]==board[4][i]&&board[2][i]==board[4][i]&&board[3][i]==board[4][i]&&board[4][i]==board[5][i])return 0;
	}
	if(board[1][1]==board[4][4]&&board[2][2]==board[4][4]&&board[3][3]==board[4][4]&&board[4][4]==board[5][5])return 0;
	if(board[5][1]==board[2][4]&&board[4][2]==board[2][4]&&board[3][3]==board[2][4]&&board[2][4]==board[1][5])return 0;
	if(cnt1!=13||cnt2!=12)return 0;
	return 1;
}
ll dfs(ll n)
{
	if(n==25)return check();
	n++;
	board[(n-1)/5+1][(n+4)%5+1]=1;
	cnt1++; 
	ll ans=dfs(n);
	board[(n-1)/5+1][(n+4)%5+1]=2;
	cnt1--;cnt2++;
	ans+=dfs(n);
	cnt2--;
	return ans;
}
int main()
{
	printf("%lld",dfs(0));
    return 0;
}





